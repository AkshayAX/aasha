"""issue-service: issues, reports, votes, photos, areas and the responsible-officer directory."""
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user, require_admin, require_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Database

from . import directory
from .directory import responsible_for
from .geo import build_geocoder, locate, ward_at
from .models import Area, BoundaryDataset, Category, DirectoryImport, Issue, Report, Ward
from .schemas import (
    AreaOut,
    CategoryOut,
    GeocodeOut,
    IssueDetailOut,
    IssueOut,
    IssuePatch,
    Page,
    ReportCreate,
    ReportCreatedOut,
    ResponsibleOut,
    ResponsibleStep,
    VoteIn,
    VoteOut,
    WardDetailOut,
    WardOut,
)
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
    # Ward boundaries (app/boundaries.py): files are cached here; `bootstrap` loads these datasets when missing.
    boundaries_dir: str = "/data/boundaries"
    boundaries_autoload: str = "gba_wards_2025"  # comma-separated dataset keys; empty disables
    boundaries_states: str = "29"                 # LGD state codes for all-India layers; "all" = everything
    # Responsible-office directory (app/directory.py, reference/directory/)
    directory_stale_days: int = 180               # verified contacts older than this are flagged for re-checking
    directory_allow_demo: bool = True             # demo contacts in previews; never outside development
    directory_demo_email: str | None = None       # where placeholder contacts point (set in .env, never committed)

    @property
    def demo_contacts(self) -> bool:
        return self.directory_allow_demo and self.is_dev
    # Ward boundaries (app/boundaries.py): files are cached here; `bootstrap` loads these datasets when missing.
    boundaries_dir: str = "/data/boundaries"
    boundaries_autoload: str = "gba_wards_2025"  # comma-separated dataset keys; empty disables
    boundaries_states: str = "29"                 # LGD state codes for all-India layers; "all" = everything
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


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await db.dispose()


app = create_app(settings, title="Aasha issue-service", lifespan=lifespan, ready_checks={"database": db.ping})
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
    geo = await locate(geocoder, session, lat, lng)
    await session.commit()
    return GeocodeOut(area=AreaOut.model_validate(geo.area) if geo.area else None, address=geo.address,
                      ward=WardOut.model_validate(geo.ward) if geo.ward else None)


# ---------------- wards ----------------
@router.get("/boundaries")
async def boundary_sources(session: AsyncSession = Depends(db.session)) -> list[dict]:
    """Current boundary datasets, for map attribution (source, licence, snapshot)."""
    rows = await session.scalars(select(BoundaryDataset).where(BoundaryDataset.retired_at.is_(None))
                                 .order_by(BoundaryDataset.key))
    return [{"key": d.key, "title": d.title, "version": d.version, "licence": d.licence,
             "attribution": d.attribution, "source_url": d.source_url, "wards": d.feature_count} for d in rows]


@router.get("/wards")
async def wards_in_view(
    min_lat: float = Query(ge=-90, le=90), min_lng: float = Query(ge=-180, le=180),
    max_lat: float = Query(ge=-90, le=90), max_lng: float = Query(ge=-180, le=180),
    zoom: int = Query(13, ge=0, le=22),
    session: AsyncSession = Depends(db.session),
) -> Response:
    """Ward outlines in a map viewport as GeoJSON, simplified to screen resolution, with open-issue counts.
    Exact geometry is only used server-side for the point-in-ward lookup."""
    if zoom < 10:
        return Response('{"type":"FeatureCollection","features":[],"note":"zoom in to see wards"}',
                        media_type="application/geo+json")
    tolerance = 360 / (256 * 2**zoom) / 2  # about half a screen pixel, in degrees
    rows = await session.execute(text("""
        SELECT w.id, w.number, w.name, w.names, w.body,
               (SELECT count(*) FROM issues i WHERE i.ward_id = w.id AND i.status = 'open') AS open_issues,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(w.geom, :tol), 6) AS geometry
        FROM wards w
        WHERE w.current AND w.geom && ST_MakeEnvelope(:min_lng, :min_lat, :max_lng, :max_lat, 4326)
        ORDER BY w.priority DESC, w.id
        LIMIT 1500"""), {"tol": tolerance, "min_lng": min_lng, "min_lat": min_lat, "max_lng": max_lng,
                         "max_lat": max_lat})
    def feature(r) -> str:  # geometry is already GeoJSON text from PostGIS: splice it in, don't re-parse it
        props = {"id": r.id, "number": r.number, "name": r.name, "names": r.names, "body": r.body,
                 "open_issues": r.open_issues}
        properties = json.dumps(props, ensure_ascii=False)
        return f'{{"type":"Feature","id":{r.id},"geometry":{r.geometry},"properties":{properties}}}'

    features = [feature(r) for r in rows]
    return Response('{"type":"FeatureCollection","features":[' + ",".join(features) + "]}",
                    media_type="application/geo+json", headers={"Cache-Control": "public, max-age=60"})


@router.get("/wards/at", response_model=WardOut | None)
async def ward_at_point(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180),
                        session: AsyncSession = Depends(db.session)):
    ward = await ward_at(session, lat, lng)
    return WardOut.model_validate(ward) if ward else None


@router.get("/wards/{ward_id}", response_model=WardDetailOut)
async def ward_detail(ward_id: int, session: AsyncSession = Depends(db.session)):
    """Public ward page data: counts and resolution time for the ward, and where its boundary comes from."""
    ward = await session.get(Ward, ward_id)
    if ward is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ward not found")
    stats = (await session.execute(text("""
        SELECT count(*) FILTER (WHERE status = 'open') AS open,
               count(*) FILTER (WHERE status = 'resolved') AS resolved,
               count(*) FILTER (WHERE status = 'open' AND severity = 'high') AS open_high_severity,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM resolved_at - created_at) / 86400)
                   FILTER (WHERE status = 'resolved') AS median_days_to_resolve,
               max(extract(epoch FROM now() - created_at) / 86400) FILTER (WHERE status = 'open')
                   AS oldest_open_days
        FROM issues WHERE ward_id = :w"""), {"w": ward_id})).one()
    source = await session.get(BoundaryDataset, ward.dataset_id)
    return WardDetailOut(
        **WardOut.model_validate(ward).model_dump(), current=ward.current,
        open=stats.open, resolved=stats.resolved, open_high_severity=stats.open_high_severity,
        median_days_to_resolve=round(stats.median_days_to_resolve, 1) if stats.median_days_to_resolve else None,
        oldest_open_days=int(stats.oldest_open_days) if stats.oldest_open_days else None,
        boundary_source=f"{source.title} ({source.version}), {source.attribution}, {source.licence}",
    )


@router.get("/directory/coverage")
async def directory_coverage(session: AsyncSession = Depends(db.session)) -> dict:
    """How much of the responsible-office directory has verified contacts (published for transparency)."""
    rows = await session.execute(text("""
        SELECT a.code, a.name, count(DISTINCT o.id) FILTER (WHERE o.kind = 'ward') AS ward_offices,
               count(p.id) AS posts,
               count(p.id) FILTER (WHERE p.contact_status = 'verified') AS verified,
               count(p.id) FILTER (WHERE p.contact_status = 'demo') AS demo,
               min(p.verified_at) FILTER (WHERE p.contact_status = 'verified') AS oldest_verification
        FROM agencies a
        JOIN offices o ON o.agency_id = a.id AND o.active
        JOIN positions p ON p.office_id = o.id AND p.active
        GROUP BY a.code, a.name ORDER BY a.code"""))
    last = await session.scalar(select(DirectoryImport).order_by(DirectoryImport.imported_at.desc()).limit(1))
    return {"agencies": [dict(r._mapping) for r in rows],
            "last_sync": last.imported_at if last else None,
            "policy": "Mail is sent only to verified contacts; others are held for review."}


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
    ward_id: int | None = None,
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
    if ward_id:
        stmt = stmt.where(Issue.ward_id == ward_id)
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


# ---------------- responsibility + digests ----------------
async def _responsibility_out(session: AsyncSession, issue: Issue, allow_demo: bool) -> ResponsibleOut:
    r = await responsible_for(session, issue)
    to = r.recipient(allow_demo=allow_demo)
    return ResponsibleOut(
        status=r.status, department=r.department, agency=r.agency.name if r.agency else None,
        agency_helpline=r.agency.helpline if r.agency else None, note=r.note,
        chain=[ResponsibleStep(
            level=s.level, office=s.office.name, office_kind=s.office.kind, title=s.position.title,
            department=s.position.department,
            holder_name=s.position.holder_name if s.position.contact_status in {"verified", "demo"} else None,
            contact_status=s.position.contact_status, verified_at=s.position.verified_at,
            source_url=s.position.source_url, recipient=s is to) for s in r.chain])


@router.get("/{issue_id}/responsible", response_model=ResponsibleOut)
async def responsible(issue_id: uuid.UUID, svc: IssueService = Depends(get_service)):
    """Who is responsible for this complaint: ward -> zone -> corporation posts for its category, and which one
    Aasha's mail goes to. Contact details are not published; only verified posts are ever mailed."""
    issue = await svc.get_issue(issue_id)
    return await _responsibility_out(svc.session, issue, settings.demo_contacts)


@router.get("/digests/preview")
async def digest_preview(level: Literal["local", "higher"] = "local",
                         session: AsyncSession = Depends(db.session)) -> dict:
    """What the scheduled mailer would send. Daily (`local`): each ward-level recipient gets its open complaints.
    Monthly (`higher`): zone Joint Commissioners / corporation Commissioners get their area's open complaints.
    Complaints with no verified recipient are listed under `held_for_review` instead of being guessed."""
    since = utcnow() - (timedelta(days=1) if level == "local" else timedelta(days=30))
    issues = (await session.scalars(select(Issue).where(Issue.status == "open", Issue.ward_id.is_not(None))
                                    .order_by(Issue.reporters_count.desc()).limit(2000))).unique().all()
    mails: dict[str, dict] = {}
    held: dict[str, int] = {}
    for issue in issues:
        r = await responsible_for(session, issue)
        chain = r.chain if level == "local" else [
            s for s in r.chain if s.position.department == "general" and s.level >= 2]
        to = next((s for s in chain if s.deliverable or (settings.demo_contacts and s.demo_deliverable)), None)
        if to is None:
            reason = "needs_contact" if r.status == "routed" else r.status
            held[reason] = held.get(reason, 0) + 1
            continue
        mail = mails.setdefault(to.position.code, {
            "to": to.position.email, "post": to.position.title, "office": to.office.name,
            "contact_status": to.position.contact_status, "issues": []})
        mail["issues"].append({"code": issue.code, "title": issue.title, "category": issue.category_id,
                               "ward": f"{issue.ward.number} {issue.ward.name}", "reporters": issue.reporters_count,
                               "new": issue.created_at >= since,
                               "days_open": (utcnow() - issue.created_at).days})
    for m in mails.values():
        m["subject"] = (f"Aasha {'daily' if level == 'local' else 'monthly'} digest: {len(m['issues'])} open "
                        f"complaint{'s' if len(m['issues']) != 1 else ''} - {m['office']}")
    return {"level": level, "since": since, "mail_count": len(mails), "mails": list(mails.values()),
            "held_for_review": held,
            "note": "Preview only: nothing is sent. Real mail goes only to verified contacts."}


# ---------------- admin: directory data (contacts, routing) ----------------
admin = APIRouter(prefix="/api/issues/admin", dependencies=[Depends(require_admin)], tags=["admin"])
FileKind = Literal["contacts", "routing"]


def _csv(content: str, filename: str) -> PlainTextResponse:
    return PlainTextResponse(content, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@admin.get("/directory/files")
async def directory_files() -> list[dict]:
    """The uploadable files: their fields, which are required, allowed values and an example row."""
    return [directory.spec_out(k) for k in directory.FILE_SPECS]


@admin.get("/directory/files/{kind}/template.csv")
async def directory_template(kind: FileKind) -> PlainTextResponse:
    return _csv(directory.template_csv(kind), f"{kind}-template.csv")


@admin.get("/directory/files/{kind}/export.csv")
async def directory_export(kind: FileKind, session: AsyncSession = Depends(db.session)) -> PlainTextResponse:
    """Current data in the upload format: download, edit in a spreadsheet, upload."""
    stamp = utcnow().strftime("%Y%m%d")
    return _csv(await directory.export_csv(session, kind), f"{kind}-{stamp}.csv")


@admin.post("/directory/files/{kind}/upload")
async def directory_upload(
    kind: FileKind,
    file: UploadFile = File(...),
    mode: Literal["update", "replace"] = Query("update", description="update: only rows in the file change; "
                                               "replace: posts missing from the file are cleared (contacts only)"),
    dry_run: bool = Query(True, description="validate and preview the changes without saving"),
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(db.session),
) -> dict:
    content = await file.read(directory.MAX_UPLOAD_BYTES + 1)
    opts = {"mode": mode, "demo_email": settings.directory_demo_email}
    if dry_run:
        return await directory.plan_upload(session, kind, content, **opts) | {"dry_run": True}
    result = await directory.apply_upload(session, kind, content, actor=user.nickname,
                                          filename=file.filename or f"{kind}.csv",
                                          demo=settings.demo_contacts and settings.seed_demo_data,
                                          **opts)
    if result["errors"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"errors": result["errors"]})
    log.warning("directory %s upload applied by %s: %s", kind, user.nickname, result["summary"])
    return result | {"dry_run": False}


@admin.get("/directory/imports")
async def directory_imports(session: AsyncSession = Depends(db.session)) -> list[dict]:
    rows = await session.scalars(select(DirectoryImport).order_by(DirectoryImport.imported_at.desc()).limit(50))
    return [{"id": r.id, "imported_at": r.imported_at, "kind": r.kind, "mode": r.mode, "actor": r.actor,
             "filename": r.filename, "report": r.report, "has_file": r.content is not None} for r in rows]


@admin.get("/directory/imports/{import_id}/file")
async def directory_import_file(import_id: int, session: AsyncSession = Depends(db.session)) -> PlainTextResponse:
    """The exact file an admin uploaded (audit; re-upload it to roll back to that state)."""
    row = await session.get(DirectoryImport, import_id)
    if row is None or row.content is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No stored file for this import")
    return _csv(row.content, row.filename or f"import-{import_id}.csv")


app.include_router(admin)
app.include_router(router)
