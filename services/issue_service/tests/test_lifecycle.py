"""Community resolution (majority of reporters), withdrawal window, edit rights and filters."""
from sqlalchemy import text

from app.main import db


async def test_only_reporters_can_vote(citizen):
    issue = (await citizen("kavya").report()).json()["issue"]
    r = await citizen("stranger").vote(issue["id"], "resolved")
    assert r.status_code == 403


async def test_majority_of_latest_votes_decides_and_history_is_kept(citizen, client):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    issue_id = (await kavya.report()).json()["issue"]["id"]
    await ravi.report()

    r = (await kavya.vote(issue_id, "resolved")).json()
    assert r["status_changed"] is True and r["issue"]["status"] == "resolved"

    r = (await ravi.vote(issue_id, "unresolved")).json()  # 1-1: a tie keeps the current status
    assert r["status_changed"] is False and r["issue"]["status"] == "resolved"

    r = (await kavya.vote(issue_id, "unresolved")).json()  # Kavya changes her mind: 0-2
    assert r["issue"]["status"] == "open"
    assert r["issue"]["reopened_count"] == 1

    detail = (await client.get(f"/api/issues/{issue_id}")).json()
    types = [e["type"] for e in detail["timeline"]]
    assert types.count("voted_resolved") == 1 and types.count("voted_unresolved") == 2
    assert "status_resolved" in types and "status_reopened" in types


async def test_same_reporter_seeing_it_again_reopens_a_resolved_issue(citizen):
    kavya = citizen("kavya")
    issue_id = (await kavya.report()).json()["issue"]["id"]
    await kavya.vote(issue_id, "resolved")
    again = (await kavya.report()).json()
    assert again["reopened"] is True
    assert again["issue"]["status"] == "open"


async def test_new_reporter_seeing_it_again_reopens_a_resolved_issue(citizen):
    kavya = citizen("kavya")
    issue_id = (await kavya.report()).json()["issue"]["id"]
    await kavya.vote(issue_id, "resolved")
    seen_again = (await citizen("ravi").report()).json()
    assert seen_again["merged"] is True
    assert seen_again["reopened"] is True, "a fresh sighting of a 'fixed' problem must reopen it"
    assert seen_again["issue"]["status"] == "open"


async def test_withdraw_own_report_within_window_only(citizen, client):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    created = (await kavya.report()).json()
    report_id = created["report_id"]

    other = await client.delete(f"/api/issues/reports/{report_id}", headers=ravi.headers)
    assert other.status_code == 403

    async with db.engine.begin() as conn:  # pothole reports can be withdrawn within 24 h
        await conn.execute(text("UPDATE reports SET created_at = now() - interval '25 hours'"))
    late = await client.delete(f"/api/issues/reports/{report_id}", headers=kavya.headers)
    assert late.status_code == 409

    async with db.engine.begin() as conn:
        await conn.execute(text("UPDATE reports SET created_at = now()"))
    ok = await client.delete(f"/api/issues/reports/{report_id}", headers=kavya.headers)
    assert ok.status_code == 200
    assert ok.json()["status"] == "withdrawn"  # its only reporter left; the issue itself is kept


async def test_withdrawing_keeps_the_issue_for_other_reporters(citizen, client):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    report_id = (await kavya.report()).json()["report_id"]
    await ravi.report()
    r = await client.delete(f"/api/issues/reports/{report_id}", headers=kavya.headers)
    assert r.json()["status"] == "open"
    assert r.json()["reporters_count"] == 1


async def test_issues_cannot_be_deleted(citizen, client):
    issue_id = (await citizen("kavya").report()).json()["issue"]["id"]
    r = await client.delete(f"/api/issues/{issue_id}")
    assert r.status_code == 405


async def test_only_the_original_reporter_can_edit_before_others_confirm(citizen, client):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    issue_id = (await kavya.report()).json()["issue"]["id"]
    assert (await client.patch(f"/api/issues/{issue_id}", json={"title": "x" * 5},
                               headers=ravi.headers)).status_code == 403
    ok = await client.patch(f"/api/issues/{issue_id}", json={"severity": "low"}, headers=kavya.headers)
    assert ok.status_code == 200 and ok.json()["severity"] == "low"
    await ravi.report()
    locked = await client.patch(f"/api/issues/{issue_id}", json={"severity": "high"}, headers=kavya.headers)
    assert locked.status_code == 409


async def test_list_filters_mine_status_and_code(citizen, client):
    kavya = citizen("kavya")
    first = (await kavya.report()).json()["issue"]
    await citizen("ravi").report(category="garbage", lat=12.95, lng=77.60)

    mine = (await client.get("/api/issues", params={"mine": "true"}, headers=kavya.headers)).json()
    assert [i["id"] for i in mine["items"]] == [first["id"]]
    assert (await client.get("/api/issues", params={"mine": "true"})).status_code == 401

    by_code = (await client.get("/api/issues", params={"code": "1", "include_total": "true"})).json()
    assert by_code["total"] == 1 and by_code["items"][0]["code"] == "AAS-00001"

    resolved = (await client.get("/api/issues", params={"status": "resolved"})).json()
    assert resolved["items"] == [] and resolved["next_cursor"] is None and resolved["total"] is None
