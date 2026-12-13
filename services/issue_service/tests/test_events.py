"""Domain events: written with the change, relayed in order, at least once; history can be backfilled."""
import httpx
import pytest
from sqlalchemy import select, update

from app import events
from app.main import db
from app.models import OutboxEvent, Report

from .conftest import KENGERI


async def outbox() -> list[OutboxEvent]:
    async with db.session_factory() as session:
        return list(await session.scalars(select(OutboxEvent).order_by(OutboxEvent.seq)))


async def test_lifecycle_records_the_facts_in_order(citizen):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    issue = (await kavya.report(photo_url="/api/issues/media/photos/ab/" + "ab" * 32 + ".jpg")).json()["issue"]
    await ravi.report()
    await kavya.vote(issue["id"], "resolved")
    await ravi.vote(issue["id"], "resolved")
    rows = await outbox()
    assert [e.type for e in rows] == ["report.created", "report.created", "issue.resolved"]
    first, second, resolved = (e.payload for e in rows)
    assert first["is_first"] and first["has_photo"] and first["issue_code"] == issue["code"]
    assert not second["is_first"] and second["first_reporter_id"] == first["user_id"]
    assert set(resolved["reporters"]) == {first["user_id"], second["user_id"]}
    assert set(resolved["votes"].values()) == {"resolved"}

    await kavya.report(lat=KENGERI[0], lng=KENGERI[1])   # seen again on the spot: reopened
    rows = await outbox()
    assert rows[-1].type == "issue.reopened" and rows[-1].payload["sighted_by"] == first["user_id"]


async def test_withdrawal_is_an_event(citizen):
    kavya = citizen("kavya")
    report_id = (await kavya.report()).json()["report_id"]
    await kavya.client.delete(f"/api/issues/reports/{report_id}", headers=kavya.headers)
    assert [e.type for e in await outbox()][-1] == "report.withdrawn"


class Recorder:
    def __init__(self, fail=0):
        self.batches, self.fail = [], fail

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            self.fail -= 1
            return httpx.Response(503)
        import json
        self.batches.append([e["type"] for e in json.loads(request.content)["events"]])
        return httpx.Response(200, json={"applied": 1})


async def test_relay_delivers_in_order_and_retries(citizen):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    await kavya.report()
    await ravi.report()
    rec = Recorder(fail=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(rec.handler)) as client:
        assert (await events.relay(db.session_factory, client, "http://users/internal/events"))["failed"] == 2
        assert (await events.relay(db.session_factory, client, "http://users/internal/events"))["sent"] == 0
        async with db.session_factory() as session:   # the retry is due now
            await session.execute(update(OutboxEvent).values(next_attempt_at=OutboxEvent.created_at))
            await session.commit()
        assert (await events.relay(db.session_factory, client, "http://users/internal/events"))["sent"] == 2
        assert (await events.relay(db.session_factory, client, "http://users/internal/events"))["sent"] == 0
    assert rec.batches == [["report.created", "report.created"]]
    assert all(e.published_at for e in await outbox())


@pytest.mark.parametrize("withdraw", [False, True])
async def test_backfill_rebuilds_history_once(citizen, withdraw):
    kavya, ravi = citizen("kavya"), citizen("ravi")
    issue = (await kavya.report()).json()["issue"]
    await ravi.report()
    await kavya.vote(issue["id"], "resolved")
    await ravi.vote(issue["id"], "resolved")
    async with db.session_factory() as session:
        if withdraw:
            await session.execute(update(Report).where(Report.user_nick == "ravi").values(deleted_at=Report.created_at))
        await session.execute(OutboxEvent.__table__.delete())   # as if these happened before the outbox existed
        await session.commit()
        added = await events.backfill(session)
    assert added == (4 if withdraw else 3)
    async with db.session_factory() as session:
        assert await events.backfill(session) == 0               # idempotent
    types = [e.type for e in await outbox()]
    assert types[:2] == ["report.created", "report.created"] and "issue.resolved" in types
