"""Points, levels and badges, computed from issue-service domain events.

Principles:
* Points are earned for outcomes other citizens verify, never for a bare action. Filing a report earns nothing
  until another citizen independently reports the same problem; a fix counts when the reporters vote it fixed.
* Every award is a row in an append-only ledger, unique per (user, rule, ref): replays and duplicate deliveries
  can't award twice. A withdrawn report reverses what it earned with compensating rows. The total on the user is
  always the ledger sum.
* A daily cap limits farming. Badges are tiered counts over the ledger and are permanent once earned.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import IssueReport, PointsEntry, ProcessedEvent, User, UserBadge

IST = ZoneInfo("Asia/Kolkata")
DAILY_CAP = 100   # points a user can earn per day (IST); resolution rewards included


@dataclass(frozen=True)
class Rule:
    id: str
    points: int
    label: str


RULES = {r.id: r for r in (
    Rule("report_confirmed", 10, "Your report was confirmed by another citizen"),
    Rule("confirmed_existing", 3, "You independently confirmed a complaint"),
    Rule("photo_evidence", 5, "Photo evidence on a confirmed report"),
    Rule("issue_fixed", 15, "A complaint you reported was fixed"),
    Rule("accurate_vote", 3, "Your vote matched what citizens confirmed"),
    Rule("caught_false_fix", 5, "You caught a complaint wrongly marked fixed"),
)}
REVERSAL = "reversal"

LEVELS = [(0, "Newcomer"), (25, "Contributor"), (100, "Active citizen"), (300, "Neighbourhood champion"),
          (750, "Civic leader"), (2000, "City champion")]
TIERS = ("bronze", "silver", "gold")


@dataclass(frozen=True)
class Badge:
    id: str
    name: str
    description: str
    unit: str
    thresholds: tuple[int, int, int]
    rules: tuple[str, ...] = ()
    distinct_wards: bool = False


BADGES = (
    Badge("eyes_on_street", "Eyes on the street", "Reports of yours that other citizens confirmed", "reports",
          (1, 5, 25), ("report_confirmed",)),
    Badge("got_it_fixed", "Got it fixed", "Complaints you reported that were fixed", "fixes", (1, 5, 25),
          ("issue_fixed",)),
    Badge("second_voice", "Second voice", "Complaints you independently confirmed", "confirmations", (3, 15, 50),
          ("confirmed_existing",)),
    Badge("photo_proof", "Photo proof", "Confirmed reports backed by a photo", "photos", (1, 10, 40),
          ("photo_evidence",)),
    Badge("honest_verifier", "Honest verifier", "Votes that matched what citizens confirmed", "votes", (5, 25, 100),
          ("accurate_vote",)),
    Badge("watchdog", "Watchdog", "Complaints wrongly marked fixed that you caught", "catches", (1, 5, 20),
          ("caught_false_fix",)),
    Badge("across_the_city", "Across the city", "Wards where your reports were confirmed or fixed", "wards",
          (3, 10, 25), ("report_confirmed", "issue_fixed"), distinct_wards=True),
)


def level_for(points: int) -> dict[str, Any]:
    idx = max(i for i, (floor, _) in enumerate(LEVELS) if points >= floor)
    floor, name = LEVELS[idx]
    nxt = LEVELS[idx + 1] if idx + 1 < len(LEVELS) else None
    return {"level": idx + 1, "name": name, "floor": floor,
            "next": {"name": nxt[1], "at": nxt[0], "remaining": nxt[0] - points} if nxt else None}


# --------------------------------------------------------------------------- applying events
class Context:
    def __init__(self, session: AsyncSession, event: dict[str, Any]) -> None:
        self.session, self.event = session, event
        self.p = event["payload"]
        self.at = datetime.fromisoformat(event["occurred_at"])
        self.touched: set[uuid.UUID] = set()

    @property
    def issue_id(self) -> uuid.UUID:
        return uuid.UUID(self.p["issue_id"])

    async def award(self, user_id: str | uuid.UUID, rule_id: str, ref: str) -> int:
        """Grant a rule once per (user, rule, ref), within the daily cap. Returns the points granted."""
        uid = uuid.UUID(str(user_id))
        if await self.session.get(User, uid) is None:
            return 0                                     # account deleted: nothing to award
        rule = RULES[rule_id]
        day_start = datetime.combine(self.at.astimezone(IST).date(), datetime.min.time(), IST)
        today = await self.session.scalar(select(func.coalesce(func.sum(PointsEntry.points), 0)).where(
            PointsEntry.user_id == uid, PointsEntry.points > 0, PointsEntry.earned_at >= day_start,
            PointsEntry.earned_at < day_start + timedelta(days=1))) or 0
        points = max(0, min(rule.points, DAILY_CAP - today))
        row = await self.session.scalar(insert(PointsEntry).values(
            user_id=uid, rule=rule.id, ref=ref, points=points, issue_id=self.issue_id,
            issue_code=self.p.get("issue_code"), ward_id=self.p.get("ward_id"), state_code=self.p.get("state_code"),
            note=None if points == rule.points else "daily cap", event_id=uuid.UUID(self.event["id"]),
            earned_at=self.at).on_conflict_do_nothing(constraint="uq_points_ledger_award").returning(PointsEntry.id))
        if row is None:
            return 0
        if points:
            await self.session.execute(update(User).where(User.id == uid).values(reputation=User.reputation + points))
        self.touched.add(uid)
        return points

    async def reverse_issue(self, user_id: str) -> None:
        """Cancel everything this user earned on this issue that isn't cancelled yet."""
        uid = uuid.UUID(str(user_id))
        reversed_ids = select(PointsEntry.reverses_id).where(PointsEntry.reverses_id.is_not(None))
        entries = list(await self.session.scalars(select(PointsEntry).where(
            PointsEntry.user_id == uid, PointsEntry.issue_id == self.issue_id, PointsEntry.rule != REVERSAL,
            PointsEntry.id.not_in(reversed_ids))))
        for e in entries:
            row = await self.session.scalar(insert(PointsEntry).values(
                user_id=uid, rule=REVERSAL, ref=f"entry:{e.id}", points=-e.points, issue_id=e.issue_id,
                issue_code=e.issue_code, ward_id=e.ward_id, state_code=e.state_code, reverses_id=e.id,
                note=f"withdrawn: {e.rule}", event_id=uuid.UUID(self.event["id"]), earned_at=self.at)
                .on_conflict_do_nothing().returning(PointsEntry.id))
            if row is not None and e.points:
                await self.session.execute(update(User).where(User.id == uid)
                                           .values(reputation=User.reputation - e.points))


async def _report_created(c: Context) -> None:
    p = c.p
    await c.session.execute(insert(IssueReport).values(
        report_id=uuid.UUID(p["report_id"]), issue_id=c.issue_id, user_id=uuid.UUID(p["user_id"]),
        is_first=bool(p["is_first"]), has_photo=bool(p["has_photo"]), withdrawn=False).on_conflict_do_nothing())
    if p["is_first"]:
        return                                             # nothing yet: a report earns once someone confirms it
    # an independent confirmation: the confirmer earns, and the original reporter's report is now confirmed
    await c.award(p["user_id"], "confirmed_existing", f"report:{p['report_id']}")
    if p["has_photo"]:
        await c.award(p["user_id"], "photo_evidence", f"report:{p['report_id']}")
    first = await c.session.scalar(select(IssueReport).where(
        IssueReport.issue_id == c.issue_id, IssueReport.is_first, IssueReport.withdrawn.is_(False)))
    if first is not None and str(first.user_id) != p["user_id"]:
        await c.award(first.user_id, "report_confirmed", f"issue:{c.issue_id}")
        if first.has_photo:
            await c.award(first.user_id, "photo_evidence", f"report:{first.report_id}")


async def _report_withdrawn(c: Context) -> None:
    await c.session.execute(update(IssueReport).where(IssueReport.report_id == uuid.UUID(c.p["report_id"]))
                            .values(withdrawn=True))
    await c.reverse_issue(c.p["user_id"])
    c.touched.add(uuid.UUID(c.p["user_id"]))


async def _issue_resolved(c: Context) -> None:
    for uid in c.p.get("reporters", []):
        await c.award(uid, "issue_fixed", f"issue:{c.issue_id}")
    for uid, vote in (c.p.get("votes") or {}).items():
        if vote == "resolved":
            await c.award(uid, "accurate_vote", f"issue:{c.issue_id}:resolved")


async def _issue_reopened(c: Context) -> None:
    caught = {uid for uid, vote in (c.p.get("votes") or {}).items() if vote == "unresolved"}
    if c.p.get("sighted_by"):
        caught.add(c.p["sighted_by"])
    for uid in caught:
        await c.award(uid, "caught_false_fix", f"issue:{c.issue_id}")


HANDLERS = {"report.created": _report_created, "report.withdrawn": _report_withdrawn,
            "issue.resolved": _issue_resolved, "issue.reopened": _issue_reopened}


async def apply_event(session: AsyncSession, event: dict[str, Any]) -> str:
    """Apply one event exactly once (the inbox row and the awards commit together)."""
    claimed = await session.scalar(insert(ProcessedEvent).values(
        id=uuid.UUID(event["id"]), type=event["type"], occurred_at=datetime.fromisoformat(event["occurred_at"]))
        .on_conflict_do_nothing().returning(ProcessedEvent.id))
    if claimed is None:
        await session.rollback()
        return "duplicate"
    handler = HANDLERS.get(event["type"])
    c = Context(session, event)
    if handler:
        await handler(c)
    for uid in c.touched:
        await evaluate_badges(session, uid, c.at)
    await session.commit()
    return "applied" if handler else "ignored"


# --------------------------------------------------------------------------- badges
def _live(user_id: uuid.UUID):
    """Ledger rows of a user that have not been reversed."""
    reversed_ids = select(PointsEntry.reverses_id).where(PointsEntry.user_id == user_id,
                                                          PointsEntry.reverses_id.is_not(None))
    return and_(PointsEntry.user_id == user_id, PointsEntry.rule != REVERSAL, PointsEntry.id.not_in(reversed_ids))


async def progress(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    counts = dict((await session.execute(select(PointsEntry.rule, func.count()).where(_live(user_id))
                                         .group_by(PointsEntry.rule))).all())
    out: dict[str, int] = {}
    for b in BADGES:
        if b.distinct_wards:
            out[b.id] = await session.scalar(select(func.count(func.distinct(PointsEntry.ward_id))).where(
                _live(user_id), PointsEntry.rule.in_(b.rules), PointsEntry.ward_id.is_not(None))) or 0
        else:
            out[b.id] = sum(counts.get(r, 0) for r in b.rules)
    return out


async def evaluate_badges(session: AsyncSession, user_id: uuid.UUID, at: datetime) -> None:
    counts = await progress(session, user_id)
    for b in BADGES:
        for tier, need in enumerate(b.thresholds, start=1):
            if counts[b.id] >= need:
                await session.execute(insert(UserBadge).values(user_id=user_id, badge=b.id, tier=tier, awarded_at=at)
                                      .on_conflict_do_nothing())


async def summary(session: AsyncSession, user: User, *, with_history: bool) -> dict[str, Any]:
    earned = {(r.badge, r.tier): r.awarded_at for r in await session.scalars(
        select(UserBadge).where(UserBadge.user_id == user.id))}
    counts = await progress(session, user.id)
    badges = []
    for b in BADGES:
        tier = max((t for (bid, t) in earned if bid == b.id), default=0)
        nxt = b.thresholds[tier] if tier < len(b.thresholds) else None
        badges.append({"id": b.id, "name": b.name, "description": b.description, "unit": b.unit,
                       "tier": tier, "tier_name": TIERS[tier - 1] if tier else None,
                       "awarded_at": earned.get((b.id, tier)), "count": counts[b.id],
                       "next_at": nxt, "thresholds": list(b.thresholds)})
    out: dict[str, Any] = {"nickname": user.nickname, "points": user.reputation, "level": level_for(user.reputation),
                           "badges": badges}
    if with_history:
        rows = await session.scalars(select(PointsEntry).where(PointsEntry.user_id == user.id)
                                      .order_by(PointsEntry.earned_at.desc(), PointsEntry.id.desc()).limit(30))
        out["history"] = [{"points": r.points, "rule": r.rule, "label": _label(r),
                           "issue_code": r.issue_code, "issue_id": r.issue_id, "note": r.note,
                           "earned_at": r.earned_at} for r in rows]
        out["rules"] = [{"id": r.id, "points": r.points, "label": r.label} for r in RULES.values()]
        out["daily_cap"] = DAILY_CAP
    return out


def _label(r: PointsEntry) -> str:
    if r.rule in RULES:
        return RULES[r.rule].label
    original = (r.note or "").removeprefix("withdrawn: ")
    return f"Report withdrawn: {RULES[original].label.lower()}" if original in RULES else "Reversed"


# --------------------------------------------------------------------------- leaderboards
def period_start(period: str, today: date | None = None) -> datetime | None:
    today = today or datetime.now(IST).date()
    if period == "week":
        start = today - timedelta(days=today.weekday())
    elif period == "month":
        start = today.replace(day=1)
    else:
        return None
    return datetime.combine(start, datetime.min.time(), IST).astimezone(UTC)


async def leaderboard(session: AsyncSession, period: str, state_code: str | None, limit: int) -> list[dict]:
    """Points earned in the period (week / month: IST calendar; all: everything), optionally only in one state.
    Aggregated from the ledger; indexed on (state_code, earned_at) and (earned_at)."""
    start = period_start(period)
    if start is None and state_code is None:
        rows = (await session.execute(select(User.nickname, User.reputation).where(User.reputation > 0)
                                      .order_by(User.reputation.desc(), User.nickname).limit(limit))).all()
    else:
        q = select(User.nickname, func.sum(PointsEntry.points).label("pts")).join(
            User, User.id == PointsEntry.user_id)
        if start is not None:
            q = q.where(PointsEntry.earned_at >= start)
        if state_code is not None:
            q = q.where(PointsEntry.state_code == state_code)
        rows = (await session.execute(q.group_by(User.nickname).having(func.sum(PointsEntry.points) > 0)
                                      .order_by(text("pts DESC"), User.nickname).limit(limit))).all()
    overall = start is None and state_code is None   # a level only makes sense for all-time totals
    return [{"rank": i, "nickname": n, "points": int(p),
             "level": level_for(int(p))["name"] if overall else None,
             "level_number": level_for(int(p))["level"] if overall else None}
            for i, (n, p) in enumerate(rows, start=1)]
