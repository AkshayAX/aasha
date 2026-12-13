"""Issue lifecycle rules.

* Dedup: a new report joins an existing issue of the same category if it is within the
  category's `dedup_radius_m` and the issue was active (or resolved) within `dedup_window_days`.
  Reporting a resolved issue again counts as an "unresolved" vote and reopens it unless the "fixed"
  votes still win outright (a fresh sighting beats a tie).
* Resolution: only active reporters may vote. Each reporter's latest vote counts;
  strict majority of cast votes decides resolved vs open; ties from votes keep the current status.
* Deletion: nobody can delete an issue. A reporter may withdraw their own report only within
  the category's `deletion_window_hours` (soft delete, kept for audit).
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.auth import CurrentUser
from aasha_common.pagination import after, decode_cursor, page_of

from . import regions
from .events import emit, reporters
from .geo import Geocoder, bbox_filter, haversine_sql, locate
from .models import Category, Issue, IssueEvent, Report, Vote
from .schemas import (
    AreaOut,
    EventOut,
    IssueDetailOut,
    IssueOut,
    IssuePatch,
    MyParticipation,
    RegionRef,
    ReportCreate,
    ReportCreatedOut,
    WardOut,
)

log = logging.getLogger(__name__)
TIMELINE_PAGE = 20

def utcnow() -> datetime:
    return datetime.now(UTC)


def issue_out(issue: Issue, distance_m: float | None = None) -> IssueOut:
    return IssueOut(
        id=issue.id, code=issue.code, category_id=issue.category_id,
        category_name=issue.category.name_en, category_icon=issue.category.icon,
        title=issue.title, titles={"en": issue.title, **(issue.titles or {})},
        description=issue.description, severity=issue.severity,
        lat=issue.lat, lng=issue.lng, address=issue.address,
        area=AreaOut.model_validate(issue.area) if issue.area else None,
        ward=WardOut.model_validate(issue.ward) if issue.ward else None,
        photo_url=issue.photo_url, status=issue.status, reporters_count=issue.reporters_count,
        resolved_votes=issue.resolved_votes, unresolved_votes=issue.unresolved_votes,
        reopened_count=issue.reopened_count, created_by_nick=issue.created_by_nick,
        created_at=issue.created_at, last_reported_at=issue.last_reported_at, resolved_at=issue.resolved_at,
        distance_m=round(distance_m, 1) if distance_m is not None else None,
    )


@dataclass
class IssueService:
    """Lifecycle rules. Every outcome other services care about is also recorded as a domain event (events.emit),
    in the same transaction: points and badges are computed from those events by user-service."""
    session: AsyncSession
    geocoder: Geocoder

    # ---------- lookups ----------
    async def category(self, category_id: str) -> Category:
        cat = await self.session.get(Category, category_id)
        if cat is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown category '{category_id}'")
        return cat

    async def get_issue(self, issue_id: uuid.UUID, *, lock: bool = False) -> Issue:
        stmt = select(Issue).where(Issue.id == issue_id)
        if lock:
            stmt = stmt.with_for_update(of=Issue)
        issue = await self.session.scalar(stmt)
        if issue is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Issue not found")
        return issue

    async def active_report(self, issue_id: uuid.UUID, user_id: uuid.UUID) -> Report | None:
        return await self.session.scalar(
            select(Report).where(Report.issue_id == issue_id, Report.user_id == user_id, Report.deleted_at.is_(None))
        )

    def _event(self, issue: Issue, type_: str, user: CurrentUser | None, at: datetime, **meta) -> None:
        self.session.add(IssueEvent(
            issue_id=issue.id, type=type_, user_id=user.id if user else None,
            user_nick=user.nickname if user else None, meta=meta or None, created_at=at,
        ))

    # ---------- dedup ----------
    async def find_duplicate(self, cat: Category, lat: float, lng: float, now: datetime) -> tuple[Issue, float] | None:
        since = now - timedelta(days=cat.dedup_window_days)
        dist = haversine_sql(Issue.lat, Issue.lng, lat, lng)
        stmt = (
            select(Issue, dist.label("d"))
            .where(
                Issue.category_id == cat.id,
                bbox_filter(Issue.lat, Issue.lng, lat, lng, cat.dedup_radius_m),
                dist <= cat.dedup_radius_m,
                or_(
                    and_(Issue.status == "open", Issue.last_reported_at >= since),
                    and_(Issue.status == "resolved", Issue.resolved_at >= since),
                ),
            )
            .order_by(dist)
            .limit(1)
            .with_for_update(of=Issue)
        )
        row = (await self.session.execute(stmt)).first()
        return (row[0], float(row[1])) if row else None

    async def nearby(self, lat: float, lng: float, category_id: str | None, radius_m: float | None,
                     limit: int = 10) -> list[IssueOut]:
        radius = radius_m
        if radius is None:
            radius = (await self.category(category_id)).dedup_radius_m * 3 if category_id else 300
        dist = haversine_sql(Issue.lat, Issue.lng, lat, lng)
        stmt = select(Issue, dist.label("d")).where(
            bbox_filter(Issue.lat, Issue.lng, lat, lng, radius), dist <= radius, Issue.status != "withdrawn"
        )
        if category_id:
            stmt = stmt.where(Issue.category_id == category_id)
        rows = (await self.session.execute(stmt.order_by(dist).limit(limit))).all()
        return [issue_out(i, d) for i, d in rows]

    # ---------- create ----------
    async def create_report(self, user: CurrentUser, body: ReportCreate,
                            now: datetime | None = None) -> ReportCreatedOut:
        now = now or utcnow()
        cat = await self.category(body.category_id)
        # Serialise dedup decisions per category so two simultaneous reports can't both create an issue.
        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"dedup:{cat.id}"})

        dup = await self.find_duplicate(cat, body.lat, body.lng, now)
        if dup:
            issue, _ = dup
            existing = await self.active_report(issue.id, user.id)
            reopened = False
            if existing is None:
                self.session.add(Report(
                    issue_id=issue.id, user_id=user.id, user_nick=user.nickname, description=body.description,
                    transcript=body.transcript, language=body.language, source=body.source,
                    lat=body.lat, lng=body.lng, photo_url=body.photo_url, created_at=now,
                ))
                issue.reporters_count += 1
                issue.photo_url = issue.photo_url or body.photo_url
                titles = dict(issue.titles or {})
                if body.title_local and body.language not in titles:
                    titles[body.language] = body.title_local.strip()
                    issue.titles = titles  # reassign so SQLAlchemy sees the JSON change
                self._event(issue, "merged", user, now)
                await self.session.flush()
                report = await self.active_report(issue.id, user.id)
                emit(self.session, "report.created", issue, now, report_id=report.id, user_id=user.id,
                     has_photo=bool(body.photo_url), is_first=False, first_reporter_id=issue.created_by)
            issue.last_reported_at = now
            if issue.status == "resolved":
                # Seeing it again means it isn't fixed: record an unresolved vote for this reporter.
                self.session.add(Vote(issue_id=issue.id, user_id=user.id, vote="unresolved", created_at=now))
                self._event(issue, "voted_unresolved", user, now, via="new_report")
                await self.session.flush()
                reopened = await self.recompute_status(issue, now, fresh_sighting=True, sighted_by=user.id)
            await self.session.flush()
            report_id = existing.id if existing else (await self.active_report(issue.id, user.id)).id
            return ReportCreatedOut(merged=True, reopened=reopened, already_reported=existing is not None,
                                    issue=issue_out(issue), report_id=report_id)

        geo = await locate(self.geocoder, self.session, body.lat, body.lng)
        issue = Issue(
            category_id=cat.id, title=body.title.strip(),
            titles={"en": body.title.strip(),
                    **({body.language: body.title_local.strip()}
                       if body.title_local and body.language != "en" else {})},
            description=body.description.strip(),
            severity=body.severity, lat=body.lat, lng=body.lng, address=geo.address,
            area_id=geo.area.id if geo.area else None, ward_id=geo.ward.id if geo.ward else None,
            photo_url=body.photo_url, status="open",
            reporters_count=1, created_by=user.id, created_by_nick=user.nickname,
            created_at=now, last_reported_at=now,
        )
        self.session.add(issue)
        await self.session.flush()
        await regions.refresh(self.session, [issue.id])
        report = Report(
            issue_id=issue.id, user_id=user.id, user_nick=user.nickname, description=body.description,
            transcript=body.transcript, language=body.language, source=body.source,
            lat=body.lat, lng=body.lng, photo_url=body.photo_url, created_at=now,
        )
        self.session.add(report)
        self._event(issue, "reported", user, now)
        await self.session.flush()
        await self.session.refresh(issue, ["category", "area", "ward"])
        emit(self.session, "report.created", issue, now, report_id=report.id, user_id=user.id,
             has_photo=bool(body.photo_url), is_first=True, first_reporter_id=user.id)
        return ReportCreatedOut(merged=False, reopened=False, already_reported=False,
                                issue=issue_out(issue), report_id=report.id)

    # ---------- votes ----------
    async def recompute_status(self, issue: Issue, now: datetime, *, fresh_sighting: bool = False,
                               sighted_by: uuid.UUID | None = None) -> bool:
        """Apply the majority rule. Returns True if the status changed.

        `fresh_sighting`: someone just reported the problem again on the spot, so a tie reopens it.
        """
        latest = (
            select(Vote.user_id, Vote.vote)
            .where(Vote.issue_id == issue.id,
                   Vote.user_id.in_(select(Report.user_id).where(Report.issue_id == issue.id,
                                                                Report.deleted_at.is_(None))))
            .distinct(Vote.user_id)
            .order_by(Vote.user_id, Vote.created_at.desc(), Vote.id.desc())
            .subquery()
        )
        votes = dict((await self.session.execute(select(latest.c.user_id, latest.c.vote))).all())
        issue.resolved_votes = sum(v == "resolved" for v in votes.values())
        issue.unresolved_votes = sum(v == "unresolved" for v in votes.values())

        if issue.status == "withdrawn":
            return False
        new_status = issue.status
        if issue.resolved_votes > issue.unresolved_votes:
            new_status = "resolved"
        elif issue.unresolved_votes > issue.resolved_votes or (
                fresh_sighting and issue.unresolved_votes == issue.resolved_votes):
            new_status = "open"
        if new_status == issue.status:
            return False
        who = await reporters(self.session, issue)
        if new_status == "resolved":
            issue.resolved_at = now
            self._event(issue, "status_resolved", None, now,
                        resolved=issue.resolved_votes, unresolved=issue.unresolved_votes)
            emit(self.session, "issue.resolved", issue, now, reporters=who, votes=votes)
        else:
            issue.reopened_count += 1
            issue.resolved_at = None
            self._event(issue, "status_reopened", None, now,
                        resolved=issue.resolved_votes, unresolved=issue.unresolved_votes)
            emit(self.session, "issue.reopened", issue, now, reporters=who, votes=votes,
                 sighted_by=sighted_by if fresh_sighting else None)
        issue.status = new_status
        return True

    async def vote(self, user: CurrentUser, issue_id: uuid.UUID, value: str,
                   now: datetime | None = None) -> tuple[Issue, bool]:
        now = now or utcnow()
        issue = await self.get_issue(issue_id, lock=True)
        if issue.status == "withdrawn":
            raise HTTPException(status.HTTP_409_CONFLICT, "This issue was withdrawn")
        if await self.active_report(issue.id, user.id) is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only citizens who reported this issue can vote on it")
        self.session.add(Vote(issue_id=issue.id, user_id=user.id, vote=value, created_at=now))
        self._event(issue, f"voted_{value}", user, now)
        await self.session.flush()
        changed = await self.recompute_status(issue, now)
        return issue, changed

    # ---------- withdraw / edit ----------
    async def withdraw_report(self, user: CurrentUser, report_id: uuid.UUID) -> Issue:
        now = utcnow()
        report = await self.session.get(Report, report_id)
        if report is None or report.deleted_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
        if report.user_id != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only withdraw your own report")
        issue = await self.get_issue(report.issue_id, lock=True)
        deadline = report.created_at + timedelta(hours=issue.category.deletion_window_hours)
        if now > deadline:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Reports in '{issue.category.name_en}' can only be withdrawn within "
                f"{issue.category.deletion_window_hours}h of posting",
            )
        report.deleted_at = now
        issue.reporters_count = max(0, issue.reporters_count - 1)
        self._event(issue, "report_withdrawn", user, now)
        if issue.reporters_count == 0:
            issue.status = "withdrawn"
        await self.session.flush()
        emit(self.session, "report.withdrawn", issue, now, report_id=report.id, user_id=user.id)
        await self.recompute_status(issue, now)
        return issue

    async def patch_issue(self, user: CurrentUser, issue_id: uuid.UUID, body: IssuePatch) -> Issue:
        now = utcnow()
        issue = await self.get_issue(issue_id, lock=True)
        if issue.created_by != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the original reporter can edit this issue")
        if issue.reporters_count > 1:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Other citizens have confirmed this issue; it can't be edited")
        if now > issue.created_at + timedelta(hours=issue.category.deletion_window_hours):
            raise HTTPException(status.HTTP_409_CONFLICT, "The edit window for this issue has passed")
        changes = body.model_dump(exclude_unset=True)
        if "category_id" in changes:
            await self.category(changes["category_id"])
        for k, v in changes.items():
            setattr(issue, k, v)
        if "title" in changes:
            issue.titles = {**(issue.titles or {}), "en": changes["title"]}
        if {"lat", "lng"} & changes.keys():
            geo = await locate(self.geocoder, self.session, issue.lat, issue.lng)
            issue.area_id, issue.address = (geo.area.id if geo.area else None), geo.address
            issue.ward_id = geo.ward.id if geo.ward else None
        self._event(issue, "edited", user, now, fields=sorted(changes))
        await self.session.flush()
        if {"lat", "lng"} & changes.keys():
            await regions.refresh(self.session, [issue.id])
        await self.session.refresh(issue, ["category", "area", "ward"])
        return issue

    # ---------- reads ----------
    async def events_page(self, issue_id: uuid.UUID, cursor: str | None, limit: int) -> tuple[list, str | None]:
        """An issue's history, newest first, one keyset page at a time."""
        key = decode_cursor(cursor, "events", ("datetime", "int"))
        stmt = select(IssueEvent).where(IssueEvent.issue_id == issue_id)
        if key is not None:
            stmt = stmt.where(after((IssueEvent.created_at, IssueEvent.id), key))
        rows = (await self.session.scalars(
            stmt.order_by(IssueEvent.created_at.desc(), IssueEvent.id.desc()).limit(limit + 1))).all()
        return page_of(rows, limit, "events", lambda e: (e.created_at, e.id))

    async def detail(self, issue_id: uuid.UUID, user: CurrentUser | None) -> IssueDetailOut:
        issue = await self.get_issue(issue_id)
        events, next_cursor = await self.events_page(issue.id, None, TIMELINE_PAGE)
        timeline_total = await self.session.scalar(
            select(func.count()).select_from(IssueEvent).where(IssueEvent.issue_id == issue.id)) or 0
        me = None
        if user:
            mine = await self.session.scalar(
                select(Report).where(Report.issue_id == issue.id, Report.user_id == user.id,
                                     Report.deleted_at.is_(None)))
            if mine:
                last_vote = await self.session.scalar(
                    select(Vote).where(Vote.issue_id == issue.id, Vote.user_id == user.id)
                    .order_by(Vote.created_at.desc(), Vote.id.desc()).limit(1)
                )
                until = mine.created_at + timedelta(hours=issue.category.deletion_window_hours)
                me = MyParticipation(
                    report_id=mine.id, reported_at=mine.created_at, can_withdraw_until=until,
                    can_withdraw=utcnow() <= until, my_vote=last_vote.vote if last_vote else None,
                    my_vote_at=last_vote.created_at if last_vote else None,
                )
        here = (f"W-{issue.ward_id}" if issue.ward_id else issue.region_body or issue.region_district
                or (f"IN-{issue.region_state}" if issue.region_state else None))
        place = await regions.resolve(self.session, here) if here else None
        trail = ([*await regions.breadcrumbs(self.session, place),
                  {"code": place.code, "level": place.level, "name": place.name}] if place else [])
        return IssueDetailOut(
            **issue_out(issue).model_dump(),
            timeline=[EventOut.model_validate(e) for e in reversed(events)],
            timeline_total=timeline_total,
            timeline_next_cursor=next_cursor,
            me=me,
            regions=[RegionRef(**c) for c in trail if c["code"] != regions.INDIA],
        )
