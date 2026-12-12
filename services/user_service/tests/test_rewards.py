"""Points and badges from domain events: verified outcomes only, exactly once, reversible, capped."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app import rewards

ISSUE = str(uuid.uuid4())
NOW = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)


def event(type_, at=NOW, issue=ISSUE, ward=21, state="29", **payload):
    return {"id": str(uuid.uuid4()), "type": type_, "occurred_at": at.isoformat(),
            "payload": {"issue_id": issue, "issue_code": "AAS-00001", "category": "road_damage", "ward_id": ward,
                        "state_code": state} | payload}


def reported(user, *, first, report=None, photo=False, first_reporter=None, **kw):
    return event("report.created", report_id=report or str(uuid.uuid4()), user_id=user, has_photo=photo,
                 is_first=first, first_reporter_id=first_reporter or user, **kw)


@pytest.fixture
def people(register):
    async def make(n):
        out = []
        for i in range(n):
            auth = await register(phone=f"98765432{i:02d}", nickname=f"citizen_{i}")
            out.append({"id": auth["user"]["id"], "token": auth["access_token"], "nick": f"citizen_{i}"})
        return out
    return make


async def send(client, *events):
    r = await client.post("/internal/events", json={"events": list(events)})
    assert r.status_code == 200, r.text
    return r.json()


async def rewards_of(client, person):
    r = await client.get("/api/users/me/rewards", headers={"Authorization": f"Bearer {person['token']}"})
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_report_earns_nothing_until_another_citizen_confirms_it(client, people):
    kavya, ravi = await people(2)
    await send(client, reported(kavya["id"], first=True, photo=True))
    assert (await rewards_of(client, kavya))["points"] == 0

    await send(client, reported(ravi["id"], first=False, first_reporter=kavya["id"]))
    k, r = await rewards_of(client, kavya), await rewards_of(client, ravi)
    assert k["points"] == 10 + 5            # confirmed, with photo evidence
    assert r["points"] == 3                 # independent confirmation
    assert {h["rule"] for h in k["history"]} == {"report_confirmed", "photo_evidence"}
    badge = next(b for b in k["badges"] if b["id"] == "eyes_on_street")
    assert badge["tier_name"] == "bronze" and badge["next_at"] == 5


async def test_fixes_and_accurate_votes_pay_and_catching_a_false_fix_pays(client, people):
    kavya, ravi = await people(2)
    await send(client, reported(kavya["id"], first=True), reported(ravi["id"], first=False,
                                                                     first_reporter=kavya["id"]))
    await send(client, event("issue.resolved", reporters=[kavya["id"], ravi["id"]],
                             votes={kavya["id"]: "resolved", ravi["id"]: "unresolved"}))
    assert (await rewards_of(client, kavya))["points"] == 10 + 15 + 3
    assert (await rewards_of(client, ravi))["points"] == 3 + 15
    await send(client, event("issue.reopened", reporters=[kavya["id"], ravi["id"]],
                             votes={kavya["id"]: "resolved", ravi["id"]: "unresolved"}, sighted_by=None))
    r = await rewards_of(client, ravi)
    assert r["points"] == 3 + 15 + 5 and any(b["id"] == "watchdog" and b["tier"] == 1 for b in r["badges"])


async def test_every_event_and_award_counts_once(client, people):
    kavya, ravi = await people(2)
    first = reported(kavya["id"], first=True)
    second = reported(ravi["id"], first=False, first_reporter=kavya["id"])
    assert await send(client, first, second) == {"applied": 2}
    assert await send(client, first, second) == {"duplicate": 2}             # redelivery
    resolved = event("issue.resolved", reporters=[kavya["id"]], votes={})
    await send(client, resolved, event("issue.resolved", reporters=[kavya["id"]], votes={}))   # resolved twice
    k = await rewards_of(client, kavya)
    assert k["points"] == 10 + 15
    assert sum(h["points"] for h in k["history"]) == k["points"]             # total == ledger sum


async def test_withdrawing_reverses_what_the_report_earned(client, people):
    kavya, ravi = await people(2)
    report = str(uuid.uuid4())
    await send(client, reported(kavya["id"], first=True),
               reported(ravi["id"], first=False, report=report, photo=True, first_reporter=kavya["id"]))
    assert (await rewards_of(client, ravi))["points"] == 8
    await send(client, event("report.withdrawn", report_id=report, user_id=ravi["id"]))
    r = await rewards_of(client, ravi)
    assert r["points"] == 0
    assert [h["points"] for h in r["history"]].count(-3) == 1
    assert r["history"][0]["label"].startswith("Report withdrawn")
    await send(client, event("report.withdrawn", report_id=report, user_id=ravi["id"]))   # a second event: no-op
    assert (await rewards_of(client, ravi))["points"] == 0


async def test_a_daily_cap_limits_farming(client, people):
    farmer, *others = await people(2)
    issues = [str(uuid.uuid4()) for _ in range(40)]
    for i in issues:   # 40 confirmations x 3 points in one day
        await send(client, reported(others[0]["id"], first=True, issue=i),
                   reported(farmer["id"], first=False, issue=i, first_reporter=others[0]["id"]))
    f = await rewards_of(client, farmer)
    assert f["points"] == rewards.DAILY_CAP
    assert any(h["note"] == "daily cap" for h in f["history"])
    tomorrow = NOW + timedelta(days=1)
    i = str(uuid.uuid4())
    await send(client, reported(others[0]["id"], first=True, issue=i, at=tomorrow),
               reported(farmer["id"], first=False, issue=i, at=tomorrow, first_reporter=others[0]["id"]))
    assert (await rewards_of(client, farmer))["points"] == rewards.DAILY_CAP + 3


async def test_leaderboards_by_period_and_state(client, people, monkeypatch):
    kavya, ravi, asha = await people(3)
    monkeypatch.setattr(rewards, "period_start", lambda period, today=None: {
        "week": NOW - timedelta(days=1), "month": NOW - timedelta(days=20)}.get(period))
    old = NOW - timedelta(days=60)
    other = str(uuid.uuid4())
    await send(client,
               reported(kavya["id"], first=True, at=old), reported(ravi["id"], first=False, at=old,
                                                                    first_reporter=kavya["id"]),
               reported(asha["id"], first=True, issue=other, state="27"),
               reported(ravi["id"], first=False, issue=other, state="27", first_reporter=asha["id"]))
    all_time = (await client.get("/api/users/leaderboard")).json()
    assert [r["nickname"] for r in all_time] == ["citizen_0", "citizen_2", "citizen_1"]
    assert all_time[0]["level"] == "Newcomer"
    week = (await client.get("/api/users/leaderboard?period=week")).json()
    assert [(r["nickname"], r["points"]) for r in week] == [("citizen_2", 10), ("citizen_1", 3)]
    maharashtra = (await client.get("/api/users/leaderboard?period=all&state=27")).json()
    assert [r["nickname"] for r in maharashtra] == ["citizen_2", "citizen_1"]


async def test_public_profile_shows_badges_but_not_history(client, people):
    kavya, ravi = await people(2)
    await send(client, reported(kavya["id"], first=True), reported(ravi["id"], first=False,
                                                                     first_reporter=kavya["id"]))
    pub = (await client.get("/api/users/profile/citizen_0/rewards")).json()
    assert pub["points"] == 10 and "history" not in pub and pub["level"]["name"] == "Newcomer"
    assert pub["level"]["next"] == {"name": "Contributor", "at": 25, "remaining": 15}


def test_levels():
    assert rewards.level_for(0)["name"] == "Newcomer"
    assert rewards.level_for(100)["name"] == "Active citizen"
    assert rewards.level_for(5000)["next"] is None
