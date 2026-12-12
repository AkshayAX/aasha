"""Domain events (transactional outbox) and their relay.

issue-service records *facts* (a report was filed, an issue was resolved...) in `outbox_events`, in the same
transaction as the change. Other services derive what they need from them: user-service turns them into points
and badges. Events are relayed in order, at least once; consumers dedupe by event id.

Event types (payload always has the issue context: issue_id, issue_code, category, ward_id, state_code):
* report.created   {report_id, user_id, has_photo, is_first, first_reporter_id}
* report.withdrawn {report_id, user_id}
* issue.resolved   {reporters: [user_id], votes: {user_id: "resolved" | "unresolved"}}
* issue.reopened   {reporters, votes, sighted_by: user_id | null}

The HTTP relay is the simple transport for this deployment; a broker (Redis Streams, Kafka) can replace it
without changing producers or the consumer contract.
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .directory import state_code_for
from .models import Issue, OutboxEvent, Report, Vote

log = logging.getLogger(__name__)
BACKOFF = [timedelta(seconds=5), timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10),
           timedelta(hours=1)]
RELAY_LOCK = 72_431_001   # pg advisory lock: one relay at a time keeps delivery in order


def issue_context(issue: Issue) -> dict[str, Any]:
    state = issue.ward.state_code if issue.ward else (state_code_for(issue.area.state) if issue.area else None)
    return {"issue_id": str(issue.id), "issue_code": issue.code, "category": issue.category_id,
            "ward_id": issue.ward_id, "state_code": state}


def emit(session: AsyncSession, type_: str, issue: Issue, at: datetime, *, event_id: uuid.UUID | None = None,
         **payload: Any) -> None:
    session.add(OutboxEvent(id=event_id or uuid.uuid4(), type=type_, aggregate_id=issue.id, occurred_at=at,
                            payload=issue_context(issue) | _jsonable(payload)))


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    return value


async def reporters(session: AsyncSession, issue: Issue) -> list[uuid.UUID]:
    return list((await session.scalars(select(Report.user_id).where(
        Report.issue_id == issue.id, Report.deleted_at.is_(None)).order_by(Report.created_at))).all())


# --------------------------------------------------------------------------- relay
async def relay(session_factory: async_sessionmaker[AsyncSession], client: httpx.AsyncClient, url: str,
                batch: int = 200) -> dict[str, int]:
    """Deliver the oldest undelivered events, in order. If the head of the queue is waiting for a retry, nothing
    behind it is sent (a consumer must never see 'resolved' before 'created')."""
    async with session_factory() as session:
        if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": RELAY_LOCK}):
            return {"sent": 0, "skipped": 1}
        rows = list(await session.scalars(select(OutboxEvent).where(OutboxEvent.published_at.is_(None))
                                          .order_by(OutboxEvent.seq).limit(batch)))
        if not rows or rows[0].next_attempt_at > datetime.now(UTC):
            return {"sent": 0, "pending": len(rows)}
        body = {"events": [{"id": str(e.id), "type": e.type, "occurred_at": e.occurred_at.isoformat(),
                            "payload": e.payload} for e in rows]}
        try:
            r = await client.post(url, json=body)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            head = rows[0]
            head.attempts += 1
            head.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            head.next_attempt_at = datetime.now(UTC) + BACKOFF[min(head.attempts, len(BACKOFF)) - 1]
            await session.commit()
            log.warning("event relay failed (%s pending, attempt %s): %s", len(rows), head.attempts, exc)
            return {"sent": 0, "failed": len(rows)}
        now = datetime.now(UTC)
        for e in rows:
            e.published_at, e.last_error = now, None
        await session.commit()
        return {"sent": len(rows)}


async def backfill(session: AsyncSession) -> int:
    """Emit events for history recorded before the outbox existed. Event ids are derived from the source rows,
    so running it again adds nothing (and the consumer would ignore repeats anyway)."""
    issues = list((await session.scalars(select(Issue).order_by(Issue.created_at))).unique().all())
    known = set((await session.scalars(select(OutboxEvent.id))).all())
    added = 0
    ns = uuid.UUID("6f1d3c2a-6a45-4c41-9a43-7b8c1d2e3f40")
    for issue in issues:
        reports = list(await session.scalars(select(Report).where(Report.issue_id == issue.id)
                                             .order_by(Report.created_at)))
        first = issue.created_by
        for r in reports:
            eid = uuid.uuid5(ns, f"report.created:{r.id}")
            if eid not in known:
                emit(session, "report.created", issue, r.created_at, event_id=eid, report_id=r.id, user_id=r.user_id,
                     has_photo=bool(r.photo_url), is_first=r.user_id == first, first_reporter_id=first)
                added += 1
            if r.deleted_at is not None:
                eid = uuid.uuid5(ns, f"report.withdrawn:{r.id}")
                if eid not in known:
                    emit(session, "report.withdrawn", issue, r.deleted_at, event_id=eid, report_id=r.id,
                         user_id=r.user_id)
                    added += 1
        if issue.status == "resolved" and issue.resolved_at:
            eid = uuid.uuid5(ns, f"issue.resolved:{issue.id}:{issue.resolved_at.isoformat()}")
            if eid not in known:
                votes = dict((await session.execute(
                    select(Vote.user_id, Vote.vote).where(Vote.issue_id == issue.id).distinct(Vote.user_id)
                    .order_by(Vote.user_id, Vote.created_at.desc(), Vote.id.desc()))).all())
                emit(session, "issue.resolved", issue, issue.resolved_at, event_id=eid,
                     reporters=await reporters(session, issue), votes=votes)
                added += 1
    await session.commit()
    return added
