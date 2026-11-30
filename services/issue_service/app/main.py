"""issue-service: issues, reports, votes, photos, areas and the responsible-officer directory."""
import logging
import uuid
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user, require_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Base, Database

from .geo import bbox_filter, build_geocoder
from .models import Area, Category, Issue, Officer, Report
from .schemas import (
    AreaOut, CategoryOut, GeocodeOut, IssueDetailOut, IssueOut, IssuePatch, OfficerOut, Page,
    ReportCreate, ReportCreatedOut, VoteIn, VoteOut,
)
from .seed import seed_demo_issues, seed_reference, upgrade_schema
from .service import IssueService, ReputationChange, issue_out, utcnow
from .storage import ALLOWED_TYPES, build_storage

log = logging.getLogger(__name__)


class Settings(BaseServiceSettings):
    service_name: str = "issue-service"
    upload_dir: str = "/data/uploads"
    max_upload_mb: int = 8
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_public_base_url: str | None = None
    geocoder_provider: str = "local"
    geocoder_max_km: float = 25.0
    nominatim_url: str = "https://nominatim.openstreetmap.org"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
storage = build_storage(settings)
geocoder = build_geocoder(settings)


async def startup(app: FastAPI) -> None:
    await db.wait_until_ready()
    await db.create_tables(Base.metadata, lock_id=2002)
    async with db.session_factory() as s:
        await upgrade_schema(s)
        await seed_reference(s)
        if settings.seed_demo_data:
            await seed_demo_issues(s, geocoder)


async def shutdown(app: FastAPI) -> None:
    await db.dispose()


app = create_app(settings, title="Aasha issue-service", on_startup=startup, on_shutdown=shutdown)
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
app.mount("/api/issues/media", StaticFiles(directory=settings.upload_dir), name="media")
router = APIRouter(prefix="/api/issues")


async def get_service(session: AsyncSession = Depends(db.session)) -> IssueService:
    return IssueService(session, geocoder)


async def push_reputation(changes: list[ReputationChange]) -> None:
    """Best effort: reputation is a side effect and must never fail the user's request."""
    if not changes:
        return
    async with httpx.AsyncClient(base_url=settings.user_service_url, timeout=5) as client:
        for c in changes:
            try:
                await client.post(f"/internal/users/{c.user_id}/reputation",
                                  json={"delta": c.delta, "reason": c.reason, "ref": c.ref})
            except httpx.HTTPError as exc:
                log.warning("reputation update failed for %s: %s", c.user_id, exc)


# ---------------- reference data ----------------
@router.get("/categories", response_model=list[CategoryOut])
async def categories(session: AsyncSession = Depends(db.session)):
    return list(await session.scalars(select(Category).order_by(Category.sort_order)))


@router.get("/areas", response_model=list[AreaOut])
async def areas(state: str | None = None, session: AsyncSession = Depends(db.session)):
    stmt = select(Area).order_by(Area.state, Area.city, Area.name)
    if state:
        stmt = stmt.where(Area.state == state)
    return list(await session.scalars(stmt))


@router.get("/geocode", response_model=GeocodeOut)
async def reverse_geocode(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180),
                          session: AsyncSession = Depends(db.session)):
    geo = await geocoder.reverse(session, lat, lng)
    await session.commit()
    return GeocodeOut(area=AreaOut.model_validate(geo.area) if geo.area else None, address=geo.address)


@router.get("/officers", response_model=list[OfficerOut])
async def officers(area_id: int | None = None, district: str | None = None,
                   session: AsyncSession = Depends(db.session)):
    stmt = select(Officer).order_by(Officer.level.desc(), Officer.department)
    if area_id:
        area = await session.get(Area, area_id)
        if area is None:
            raise HTTPException(404, "Area not found")
        stmt = stmt.where(or_(Officer.area_id == area_id,
                              (Officer.level == "higher") & (Officer.district == area.district)))
    elif district:
        stmt = stmt.where(Officer.district == district)
    return list(await session.scalars(stmt.limit(200)))


# ---------------- photos ----------------
@router.post("/uploads")
async def upload_photo(file: UploadFile = File(...), _: CurrentUser = Depends(require_user)) -> dict:
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a JPEG, PNG, WebP or HEIC photo")
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Max {settings.max_upload_mb} MB")
    return {"url": await storage.save(data, file.content_type), "storage": storage.name}


# ---------------- issues ----------------
@router.get("", response_model=Page)
async def list_issues(
    status_: Literal["open", "resolved", "withdrawn", "all"] = Query("all", alias="status"),
    category: str | None = None,
    state: str | None = None,
    district: str | None = None,
    city: str | None = None,
    area_id: int | None = None,
    mine: bool = False,
    q: str | None = Query(None, max_length=80),
    code: str | None = Query(None, max_length=20, description="Complaint code, e.g. AAS-00031 or 31"),
    min_lat: float | None = None, min_lng: float | None = None,
    max_lat: float | None = None, max_lng: float | None = None,
    sort: Literal["recent", "reporters"] = "recent",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: CurrentUser | None = Depends(optional_user),
    session: AsyncSession = Depends(db.session),
):
    stmt = select(Issue).outerjoin(Area, Issue.area_id == Area.id)
    if status_ != "all":
        stmt = stmt.where(Issue.status == status_)
    else:
        stmt = stmt.where(Issue.status != "withdrawn")
    if category:
        stmt = stmt.where(Issue.category_id == category)
    if state:
        stmt = stmt.where(Area.state == state)
    if district:
        stmt = stmt.where(Area.district == district)
    if city:
        stmt = stmt.where(Area.city == city)
    if area_id:
        stmt = stmt.where(Issue.area_id == area_id)
    if mine:
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login required for 'mine'")
        stmt = stmt.where(Issue.id.in_(
            select(Report.issue_id).where(Report.user_id == user.id, Report.deleted_at.is_(None))))
    if code:
        digits = "".join(ch for ch in code if ch.isdigit())
        if not digits:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid complaint code")
        stmt = stmt.where(Issue.number == int(digits))
    if q:
        stmt = stmt.where(or_(Issue.title.ilike(f"%{q}%"), Issue.description.ilike(f"%{q}%")))
    if None not in (min_lat, min_lng, max_lat, max_lng):
        stmt = stmt.where(Issue.lat.between(min_lat, max_lat), Issue.lng.between(min_lng, max_lng))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    order = (Issue.reporters_count.desc(), Issue.last_reported_at.desc()) if sort == "reporters" \
        else (Issue.last_reported_at.desc(),)
    rows = (await session.scalars(stmt.order_by(*order).limit(limit).offset(offset))).unique().all()
    return Page(total=total or 0, items=[issue_out(i) for i in rows])


@router.get("/nearby", response_model=list[IssueOut])
async def nearby(lat: float, lng: float, category: str | None = None, radius_m: float | None = Query(None, le=5000),
                 svc: IssueService = Depends(get_service)):
    return await svc.nearby(lat, lng, category, radius_m)


@router.post("/reports", response_model=ReportCreatedOut, status_code=201)
async def create_report(body: ReportCreate, tasks: BackgroundTasks, user: CurrentUser = Depends(require_user),
                        svc: IssueService = Depends(get_service)):
    result = await svc.create_report(user, body)
    await svc.session.commit()
    tasks.add_task(push_reputation, svc.reputation)
    return result


@router.delete("/reports/{report_id}", response_model=IssueOut)
async def withdraw_report(report_id: uuid.UUID, tasks: BackgroundTasks, user: CurrentUser = Depends(require_user),
                          svc: IssueService = Depends(get_service)):
    issue = await svc.withdraw_report(user, report_id)
    await svc.session.commit()
    tasks.add_task(push_reputation, svc.reputation)
    return issue_out(issue)


@router.get("/{issue_id}", response_model=IssueDetailOut)
async def get_issue(issue_id: uuid.UUID, user: CurrentUser | None = Depends(optional_user),
                    svc: IssueService = Depends(get_service)):
    return await svc.detail(issue_id, user)


@router.patch("/{issue_id}", response_model=IssueOut)
async def patch_issue(issue_id: uuid.UUID, body: IssuePatch, user: CurrentUser = Depends(require_user),
                      svc: IssueService = Depends(get_service)):
    issue = await svc.patch_issue(user, issue_id, body)
    await svc.session.commit()
    return issue_out(issue)


@router.post("/{issue_id}/votes", response_model=VoteOut)
async def vote(issue_id: uuid.UUID, body: VoteIn, tasks: BackgroundTasks, user: CurrentUser = Depends(require_user),
               svc: IssueService = Depends(get_service)):
    issue, changed = await svc.vote(user, issue_id, body.vote)
    await svc.session.commit()
    tasks.add_task(push_reputation, svc.reputation)
    return VoteOut(issue=issue_out(issue), status_changed=changed)


# ---------------- digests (preview of the daily/monthly authority mail) ----------------
@router.get("/digests/preview")
async def digest_preview(level: Literal["local", "higher"] = "local", district: str | None = None,
                         session: AsyncSession = Depends(db.session)) -> dict:
    """What the scheduled mailer would send: local officers daily, higher officers monthly."""
    since = utcnow() - (timedelta(days=1) if level == "local" else timedelta(days=30))
    stmt = (select(Issue).join(Area, Issue.area_id == Area.id)
            .where(Issue.last_reported_at >= since, Issue.status != "withdrawn"))
    if district:
        stmt = stmt.where(Area.district == district)
    issues = (await session.scalars(stmt.order_by(Issue.reporters_count.desc()).limit(500))).unique().all()
    off_stmt = select(Officer).where(Officer.level == level)
    if district:
        off_stmt = off_stmt.where(Officer.district == district)
    officers_ = (await session.scalars(off_stmt)).all()
    mails = []
    for o in officers_:
        relevant = [i for i in issues if i.area and (
            (o.level == "local" and i.area_id == o.area_id and i.category.department == o.department)
            or (o.level == "higher" and i.area.district == o.district))]
        if relevant:
            mails.append({
                "to": o.email, "officer": o.name, "designation": o.designation,
                "subject": f"Aasha {'daily' if level == 'local' else 'monthly'} civic digest - {len(relevant)} issues",
                "issues": [{"code": i.code, "title": i.title, "status": i.status,
                            "reporters": i.reporters_count, "area": i.area.name} for i in relevant[:50]],
            })
    return {"level": level, "since": since, "mail_count": len(mails), "mails": mails,
            "note": "Preview only - officer directory is demo data; no mail is sent in the prototype."}


app.include_router(router)
