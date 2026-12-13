"""issue-service: issues, reports, votes, photos, areas and the responsible-officer directory."""
import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user, require_admin, require_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Database
from aasha_common.pagination import after, decode_cursor, page_of

from . import boundaries, digest, directory, images, mailer, regions
from .directory import responsible_for
from .geo import build_geocoder, locate, ward_at
from .models import Area, BoundaryDataset, Category, DigestRun, DirectoryImport, Issue, OutboundMail, Report, Ward
from .schemas import (
    AreaOut,
    CategoryOut,
    EventOut,
    EventPage,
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
from .service import IssueService, issue_out, utcnow
from .storage import build_storage

log = logging.getLogger(__name__)


class Settings(BaseServiceSettings):
    service_name: str = "issue-service"
    upload_dir: str = "/data/uploads"
    max_upload_mb: int = 8
    max_image_megapixels: int = 40
    image_workers: int = 2   # photos decoded at once per process (each can take ~100 MB while decoding)
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_public_base_url: str | None = None
    # Ward boundaries (app/boundaries.py): files are cached here; `bootstrap` loads these datasets when missing.
    boundaries_dir: str = "/data/boundaries"
    # A fresh install loads urban wards for all of India (SBM) plus Bengaluru's newer GBA 2025 map.
    boundaries_autoload: str = "gba_wards_2025,sbm_wards"  # comma-separated dataset keys; empty disables
    boundaries_states: str = "all"                          # LGD state codes for all-India layers, or "all"
    # Responsible-office directory (app/directory.py, reference/directory/)
    directory_stale_days: int = 180               # verified contacts older than this are flagged for re-checking
    directory_allow_demo: bool = True             # demo contacts in previews; never outside development
    directory_demo_email: str | None = None       # where placeholder contacts point (set in .env, never committed)

    # Mail and digests (app/digest.py, app/mailer.py)
    public_base_url: str = "http://localhost:3000"   # links in mails; photos are embedded while this is localhost
    mail_transport: Literal["outbox", "smtp", "ses"] = "outbox"   # outbox: write .eml files, send nothing
    mail_from: str = "Aasha <noreply@aasha.invalid>"
    mail_reply_to: str | None = None
    mail_outbox_dir: str = "/data/mail-outbox"
    mail_rate_per_sec: float = 1.0
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    ses_region: str | None = None
    # Automatic daily / monthly digests. Off by default: digests go out only when an admin sends them.
    digest_auto_send: bool = False
    digest_timezone: str = "Asia/Kolkata"
    digest_daily_at: str = "08:00"
    digest_monthly_day: int = 1

    @property
    def demo_contacts(self) -> bool:
        return self.directory_allow_demo and self.is_dev

    def digest_config(self) -> "digest.DigestConfig":
        return digest.DigestConfig(public_base_url=self.public_base_url, timezone=self.digest_timezone,
                                   allow_demo=self.demo_contacts)

    def mail_config(self) -> "mailer.MailConfig":
        return mailer.MailConfig(
            transport=self.mail_transport, mail_from=self.mail_from, reply_to=self.mail_reply_to,
            outbox_dir=self.mail_outbox_dir, upload_dir=self.upload_dir, rate_per_sec=self.mail_rate_per_sec,
            smtp_host=self.smtp_host, smtp_port=self.smtp_port, smtp_user=self.smtp_user,
            smtp_password=self.smtp_password, ses_region=self.ses_region)

    def schedule(self) -> "mailer.Schedule":
        hh, mm = (int(x) for x in self.digest_daily_at.split(":"))
        return mailer.Schedule(enabled=self.digest_auto_send, daily_at=time(hh, mm),
                               monthly_day=self.digest_monthly_day)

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


# Region data is public and the same for every viewer: shared caches (the gateway, a CDN) may keep it briefly.
PUBLIC_CACHE = "public, max-age=60, stale-while-revalidate=300"


@router.get("/regions/search")
async def region_search(response: Response, q: str = Query(min_length=2, max_length=60),
                        session: AsyncSession = Depends(db.session)) -> list[dict]:
    """Find a state, district or city / town by name."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    return await regions.search(session, q)


@router.get("/regions/{code}")
async def region_page(code: str, lang: str = Query("en", max_length=5),
                      session: AsyncSession = Depends(db.session)) -> Response:
    """Public page data for a region: IN (India), IN-<state>, DIST-..., a city / town or authority code, W-<ward>.
    Counts, time to resolve, monthly trend, oldest pending complaints and the regions one level down."""
    region = await regions.resolve(session, code)
    if region is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such region")
    body = await regions.page(session, region, lang)
    return Response(json.dumps(body, default=str, ensure_ascii=False), media_type="application/json",
                    headers={"Cache-Control": PUBLIC_CACHE})


@router.get("/regions/{code}/children/{kind}")
async def region_children(response: Response, code: str, kind: Literal["states", "districts", "cities", "wards"],
                          cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                          session: AsyncSession = Depends(db.session)) -> dict:
    """Further pages of a region page's child list (most open complaints first)."""
    region = await regions.resolve(session, code)
    if region is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such region")
    if kind not in regions.CHILD_KINDS.get(region.level, []):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"A {region.level} page has no {kind} list")
    items, next_cursor, total = await regions.child_page(session, region, kind, cursor, limit)
    response.headers["Cache-Control"] = PUBLIC_CACHE
    return {"items": items, "next_cursor": next_cursor, "total": total}


@router.get("/directory/coverage")
async def directory_coverage(session: AsyncSession = Depends(db.session)) -> dict:
    """How much of the national responsible-office directory has verified contacts, per state (published for
    transparency)."""
    rows = await session.execute(text("""
        SELECT a.state_code AS code,
               count(DISTINCT o.id) FILTER (WHERE o.kind IN ('corporation', 'municipality')) AS bodies,
               count(DISTINCT o.id) FILTER (WHERE o.kind = 'ward') AS ward_offices,
               count(DISTINCT o.id) FILTER (WHERE o.kind = 'district') AS districts,
               count(p.id) AS posts,
               count(p.id) FILTER (WHERE p.contact_status = 'verified') AS verified,
               count(p.id) FILTER (WHERE p.contact_status = 'demo') AS demo,
               min(p.verified_at) FILTER (WHERE p.contact_status = 'verified') AS oldest_verification
        FROM agencies a
        JOIN offices o ON o.agency_id = a.id AND o.active
        JOIN positions p ON p.office_id = o.id AND p.active
        GROUP BY a.state_code"""))
    regions = [dict(r._mapping) | {"name": boundaries.LGD_STATES.get(r.code or "", "Unassigned")} for r in rows]
    last = await session.scalar(select(DirectoryImport).where(DirectoryImport.kind == "sync")
                                .order_by(DirectoryImport.imported_at.desc()).limit(1))
    return {"regions": sorted(regions, key=lambda r: -r["posts"]),
            "last_sync": last.imported_at if last else None,
            "policy": "Mail is sent only to verified contacts; others are held for review."}


# ---------------- photos ----------------
_image_slots = asyncio.Semaphore(settings.image_workers)


@router.post("/uploads")
async def upload_photo(file: UploadFile = File(...), user: CurrentUser = Depends(require_user)) -> dict:
    """Accept one photo. It is decoded and re-encoded server-side (see app/images.py): the stored file is a clean
    JPEG without metadata, whatever was sent. The response's `url` is the only kind of photo URL reports accept."""
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Photos can be at most {settings.max_upload_mb} MB")
    async with _image_slots:
        try:
            photo = await run_in_threadpool(images.process, data, settings.max_image_megapixels * 1_000_000)
        except images.ImageRejected as e:
            log.info("photo rejected for %s: %s", user.nickname, e)
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e)) from None
    url, thumb = await storage.save_photo(photo.digest, photo.full, photo.thumb)
    return {"url": url, "thumb_url": thumb, "width": photo.width, "height": photo.height,
            "bytes": len(photo.full), "storage": storage.name}


def _check_photo(url: str | None) -> None:
    if url and not storage.owns(url):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "photo_url must be a URL returned by POST /api/issues/uploads")


# ---------------- issues ----------------
ISSUE_SORTS = {
    # sort -> (keyset columns, all descending; the unique id last breaks ties), cursor value kinds
    "recent": ((Issue.last_reported_at, Issue.id), ("datetime", "uuid")),
    "reporters": ((Issue.reporters_count, Issue.last_reported_at, Issue.id), ("int", "datetime", "uuid")),
}


def region_filter(code: str):
    """Filter by a region page code using the indexed region columns (see regions.py for the codes)."""
    if code == regions.INDIA:
        return None
    if code.startswith("W-") and code[2:].isdigit():
        return Issue.ward_id == int(code[2:])
    if code.startswith("IN-"):
        return Issue.region_state == code[3:]
    if code.startswith("DIST-"):
        return Issue.region_district == code
    return or_(Issue.region_body == code, Issue.region_body.like(f"{code}-%"))


@router.get("", response_model=Page)
async def list_issues(
    status_: Literal["open", "resolved", "withdrawn", "all"] = Query("all", alias="status"),
    category: str | None = None,
    region: str | None = Query(None, max_length=64, description="Region code: IN-29, DIST-..., GBA-5, W-281"),
    state: str | None = None,
    district: str | None = None,
    city: str | None = None,
    area_id: int | None = None,
    ward_id: int | None = None,
    mine: bool = False,
    q: str | None = Query(None, max_length=80),
    code: str | None = Query(None, max_length=20, description="Complaint code, e.g. AAS-00031 or 31"),
    ids: str | None = Query(None, max_length=2000, description="Comma-separated issue ids (at most 50)"),
    min_lat: float | None = None, min_lng: float | None = None,
    max_lat: float | None = None, max_lng: float | None = None,
    sort: Literal["recent", "reporters"] = "recent",
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = Query(None, max_length=512, description="next_cursor from the previous page"),
    include_total: bool = Query(False, description="Also count all matches (slower; first page only)"),
    user: CurrentUser | None = Depends(optional_user),
    session: AsyncSession = Depends(db.session),
):
    stmt = select(Issue)
    if status_ != "all":
        stmt = stmt.where(Issue.status == status_)
    else:
        stmt = stmt.where(Issue.status != "withdrawn")
    if category:
        stmt = stmt.where(Issue.category_id == category)
    if region and (cond := region_filter(region)) is not None:
        stmt = stmt.where(cond)
    if state or district or city:  # free-text place names (dashboard filters); region= is the indexed path
        stmt = stmt.join(Area, Issue.area_id == Area.id)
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
    if ids:
        try:
            wanted = [uuid.UUID(x) for x in ids.split(",") if x.strip()]
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "ids must be issue UUIDs") from exc
        if len(wanted) > 50:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "At most 50 ids")
        stmt = stmt.where(Issue.id.in_(wanted))
    if q:
        stmt = stmt.where(or_(Issue.title.ilike(f"%{q}%"), Issue.description.ilike(f"%{q}%")))
    if None not in (min_lat, min_lng, max_lat, max_lng):
        stmt = stmt.where(Issue.lat.between(min_lat, max_lat), Issue.lng.between(min_lng, max_lng))

    total = None
    if include_total and cursor is None:
        total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    columns, kinds = ISSUE_SORTS[sort]
    key = decode_cursor(cursor, f"issues:{sort}", kinds)
    if key is not None:
        stmt = stmt.where(after(columns, key))
    rows = (await session.scalars(stmt.order_by(*(c.desc() for c in columns)).limit(limit + 1))).unique().all()
    items, next_cursor = page_of(rows, limit, f"issues:{sort}", lambda i: tuple(getattr(i, c.key) for c in columns))
    return Page(items=[issue_out(i) for i in items], next_cursor=next_cursor, total=total)


MAP_PIN_LIMIT = 500


@router.get("/map")
async def issues_on_map(
    min_lat: float = Query(ge=-90, le=90), min_lng: float = Query(ge=-180, le=180),
    max_lat: float = Query(ge=-90, le=90), max_lng: float = Query(ge=-180, le=180),
    zoom: int = Query(ge=0, le=22),
    status_: Literal["open", "resolved", "all"] = Query("all", alias="status"),
    category: str | None = None,
    session: AsyncSession = Depends(db.session),
) -> dict:
    """What the map shows for a viewport. Zoomed in (or few complaints in view): the complaints themselves,
    most-reported first. Zoomed out: counts per grid cell (~64 px), so a whole state costs one small query
    and nothing beyond the visible area is ever sent."""
    # qualified: the complaint query eager-joins areas, which has its own lat/lng
    where = ["issues.lat BETWEEN :min_lat AND :max_lat", "issues.lng BETWEEN :min_lng AND :max_lng",
             "issues.status = :status" if status_ != "all" else "issues.status <> 'withdrawn'"]
    params: dict = {"min_lat": min_lat, "max_lat": max_lat, "min_lng": min_lng, "max_lng": max_lng,
                    "status": status_}
    if category:
        where.append("issues.category_id = :category")
        params["category"] = category
    cond = " AND ".join(where)
    in_view = await session.scalar(text(f"SELECT count(*) FROM issues WHERE {cond}"), params) or 0
    if zoom >= 14 or in_view <= MAP_PIN_LIMIT:
        stmt = (select(Issue).where(text(cond))
                .order_by(Issue.reporters_count.desc(), Issue.last_reported_at.desc(), Issue.id.desc())
                .limit(MAP_PIN_LIMIT))
        rows = (await session.scalars(stmt, params)).unique().all()
        return {"kind": "issues", "in_view": in_view, "truncated": in_view > len(rows),
                "items": [issue_out(i).model_dump(mode="json") for i in rows]}
    cell = 360 / 2**zoom / 4  # degrees per ~64 screen pixels at this zoom
    rows = await session.execute(text(f"""
        SELECT count(*) AS issues, count(*) FILTER (WHERE issues.status = 'open') AS open,
               sum(issues.reporters_count) AS reporters, avg(issues.lat) AS lat, avg(issues.lng) AS lng
        FROM issues WHERE {cond}
        GROUP BY floor(issues.lat / :cell), floor(issues.lng / :cell)
        ORDER BY count(*) DESC LIMIT 2000"""), params | {"cell": cell})
    return {"kind": "clusters", "in_view": in_view, "truncated": False,
            "items": [{"lat": float(r.lat), "lng": float(r.lng), "issues": r.issues, "open": r.open,
                       "reporters": int(r.reporters or 0)} for r in rows]}


@router.get("/nearby", response_model=list[IssueOut])
async def nearby(lat: float, lng: float, category: str | None = None, radius_m: float | None = Query(None, le=5000),
                 svc: IssueService = Depends(get_service)):
    return await svc.nearby(lat, lng, category, radius_m)


@router.post("/reports", response_model=ReportCreatedOut, status_code=201)
async def create_report(body: ReportCreate, user: CurrentUser = Depends(require_user),
                        svc: IssueService = Depends(get_service)):
    _check_photo(body.photo_url)
    result = await svc.create_report(user, body)
    await svc.session.commit()
    return result


@router.delete("/reports/{report_id}", response_model=IssueOut)
async def withdraw_report(report_id: uuid.UUID, user: CurrentUser = Depends(require_user),
                          svc: IssueService = Depends(get_service)):
    issue = await svc.withdraw_report(user, report_id)
    await svc.session.commit()
    return issue_out(issue)


@router.get("/{issue_id}", response_model=IssueDetailOut)
async def get_issue(issue_id: uuid.UUID, user: CurrentUser | None = Depends(optional_user),
                    svc: IssueService = Depends(get_service)):
    return await svc.detail(issue_id, user)


@router.patch("/{issue_id}", response_model=IssueOut)
async def patch_issue(issue_id: uuid.UUID, body: IssuePatch, user: CurrentUser = Depends(require_user),
                      svc: IssueService = Depends(get_service)):
    _check_photo(body.photo_url)
    issue = await svc.patch_issue(user, issue_id, body)
    await svc.session.commit()
    return issue_out(issue)


@router.post("/{issue_id}/votes", response_model=VoteOut)
async def vote(issue_id: uuid.UUID, body: VoteIn, user: CurrentUser = Depends(require_user),
               svc: IssueService = Depends(get_service)):
    issue, changed = await svc.vote(user, issue_id, body.vote)
    await svc.session.commit()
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


@router.get("/{issue_id}/events", response_model=EventPage)
async def issue_events(issue_id: uuid.UUID, cursor: str | None = Query(None, max_length=512),
                       limit: int = Query(50, ge=1, le=100), svc: IssueService = Depends(get_service)):
    """An issue's full history, newest first, a page at a time (the detail embeds the newest page)."""
    await svc.get_issue(issue_id)
    items, next_cursor = await svc.events_page(issue_id, cursor, limit)
    return EventPage(items=[EventOut.model_validate(e) for e in items], next_cursor=next_cursor)


@router.get("/{issue_id}/responsible", response_model=ResponsibleOut)
async def responsible(issue_id: uuid.UUID, svc: IssueService = Depends(get_service)):
    """Who is responsible for this complaint: ward -> zone -> corporation posts for its category, and which one
    Aasha's mail goes to. Contact details are not published; only verified posts are ever mailed."""
    issue = await svc.get_issue(issue_id)
    return await _responsibility_out(svc.session, issue, settings.demo_contacts)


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
async def directory_export(kind: FileKind, state: str | None = Query(None, description="LGD state code, e.g. 29"),
                           session: AsyncSession = Depends(db.session)) -> PlainTextResponse:
    """Current data in the upload format: download, edit in a spreadsheet, upload. Contacts: one state per file."""
    stamp = utcnow().strftime("%Y%m%d")
    suffix = f"-state{state}" if state else ""
    return _csv(await directory.export_csv(session, kind, state), f"{kind}{suffix}-{stamp}.csv")


@admin.post("/directory/files/{kind}/upload", response_model=None)
async def directory_upload(
    kind: FileKind,
    file: UploadFile = File(...),
    mode: Literal["update", "replace"] = Query("update", description="update: only rows in the file change; "
                                               "replace: posts missing from the file are cleared (contacts only)"),
    dry_run: bool = Query(True, description="validate and preview the changes without saving"),
    report: bool = Query(False, description="with dry_run: every problem and change as a CSV, for review"),
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(db.session),
) -> Response | dict:
    content = await file.read(directory.MAX_UPLOAD_BYTES + 1)
    opts = {"mode": mode, "demo_email": settings.directory_demo_email}
    if dry_run and report:
        plan = await directory.plan_upload(session, kind, content, full=True, **opts)
        return Response(directory.plan_report_csv(plan), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{kind}-check-report.csv"'})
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


async def _admin_page(session: AsyncSession, model, time_col, cursor: str | None, limit: int, sort: str):
    """Newest-first keyset page over (time, id) for the admin audit lists."""
    key = decode_cursor(cursor, sort, ("datetime", "int"))
    stmt = select(model)
    if key is not None:
        stmt = stmt.where(after((time_col, model.id), key))
    rows = (await session.scalars(stmt.order_by(time_col.desc(), model.id.desc()).limit(limit + 1))).all()
    return page_of(rows, limit, sort, lambda r: (getattr(r, time_col.key), r.id))


@admin.get("/directory/imports")
async def directory_imports(cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                            session: AsyncSession = Depends(db.session)) -> dict:
    rows, nxt = await _admin_page(session, DirectoryImport, DirectoryImport.imported_at, cursor, limit, "imports")
    return {"next_cursor": nxt, "items": [
        {"id": r.id, "imported_at": r.imported_at, "kind": r.kind, "mode": r.mode, "actor": r.actor,
         "filename": r.filename, "report": r.report, "has_file": r.content is not None} for r in rows]}


@admin.get("/directory/imports/{import_id}/file")
async def directory_import_file(import_id: int, session: AsyncSession = Depends(db.session)) -> PlainTextResponse:
    """The exact file an admin uploaded (audit; re-upload it to roll back to that state)."""
    row = await session.get(DirectoryImport, import_id)
    if row is None or row.content is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No stored file for this import")
    return _csv(row.content, row.filename or f"import-{import_id}.csv")


# ---------------- admin: digests and mail ----------------
DigestKind = Literal["daily", "monthly"]


def _period_day(kind: str, period: date | None) -> date:
    today = datetime.now(digest.DigestConfig(timezone=settings.digest_timezone).tz).date()
    if kind == "daily":
        return period or today
    return (period or digest.previous_month(today)).replace(day=1)


@admin.get("/digests/preview")
async def digests_preview(kind: DigestKind = "daily", period: date | None = None,
                          q: str | None = Query(None, max_length=80, description="Filter by post, office or email"),
                          cursor: str | None = Query(None, max_length=512), limit: int = Query(25, ge=1, le=100),
                          session: AsyncSession = Depends(db.session)) -> dict:
    """Who would get which digest for a period (default: today / last month). Nothing is written or sent.

    Totals cover every recipient; the recipients themselves come a page at a time, most complaints first."""
    full = await digest.preview(session, kind, _period_day(kind, period), settings.digest_config())
    mails = full.pop("mails")
    totals = {"mails": len(mails), "issues": sum(m["issues"] for m in mails)}
    if q:
        needle = q.lower()
        mails = [m for m in mails if needle in f"{m['post']} {m['office']} {m['to']}".lower()]
    mails.sort(key=lambda m: (-m["issues"], m["position_code"]))
    key = decode_cursor(cursor, f"digest:{kind}", ("int", "str"))
    if key is not None:
        mails = [m for m in mails if (-m["issues"], m["position_code"]) > (-key[0], key[1])]
    items, next_cursor = page_of(mails, limit, f"digest:{kind}", lambda m: (m["issues"], m["position_code"]))
    return full | {"totals": totals, "matching": len(mails) if key is None else None, "mails": items,
                   "next_cursor": next_cursor, "transport": settings.mail_transport}


@admin.get("/digests/preview/{position_code:path}.html")
async def digest_preview_html(position_code: str, kind: DigestKind = "daily", period: date | None = None,
                              session: AsyncSession = Depends(db.session)) -> Response:
    """The mail exactly as rendered (inline photos shown from their URL instead of cid: parts)."""
    rendered = await digest.render_one(session, kind, _period_day(kind, period), position_code,
                                       settings.digest_config())
    if rendered is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This post gets no digest for that period")
    html = rendered.html
    for img in rendered.inline_images:
        html = html.replace(f"cid:{img['cid']}", img["url"])
    return Response(html, media_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": "default-src 'none'; img-src 'self' https: data:; "
                             "style-src 'unsafe-inline'"})


@admin.post("/digests/run")
async def digests_run(kind: DigestKind = "daily", period: date | None = None, again: bool = False,
                      user: CurrentUser = Depends(require_admin),
                      session: AsyncSession = Depends(db.session)) -> dict:
    """Build and queue a digest now (the worker sends it within a minute). Once per period unless `again`."""
    result = await digest.enqueue(session, kind, _period_day(kind, period), settings.digest_config(),
                                  actor=user.nickname, again=again)
    log.warning("digest %s run by %s: %s", kind, user.nickname, result)
    return result | {"transport": settings.mail_transport}


@admin.post("/digests/send-now")
async def digests_send_now(kind: DigestKind = "daily", position_code: str | None = None,
                           user: CurrentUser = Depends(require_admin),
                           session: AsyncSession = Depends(db.session)) -> dict:
    """Build a fresh copy of the digest (all posts, or one) and send it right away instead of waiting for the
    worker. Recorded as a new run, so the scheduled mails are unaffected."""
    if position_code is None and settings.mail_transport != "outbox" and not settings.is_dev:
        raise HTTPException(status.HTTP_409_CONFLICT, "Send-now for every post is disabled in production")
    result = await digest.enqueue(session, kind, _period_day(kind, None), settings.digest_config(),
                                  actor=user.nickname, again=True, only=position_code)
    if position_code and not result.get("mails"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This post gets no digest for that period")
    cfg = settings.mail_config()
    counts = await mailer.send_due(db.session_factory, mailer.transport_for(cfg), cfg, ids=result["mail_ids"])
    mails = await session.scalars(select(OutboundMail).where(OutboundMail.id.in_(result["mail_ids"])))
    log.warning("digest %s sent now by %s (%s): %s", kind, user.nickname, position_code or "all posts", counts)
    return {"kind": kind, "period": result["period"], "run": result["run"], "transport": settings.mail_transport,
            "counts": counts, "mails": [{"to": m.to_email, "subject": m.subject, "status": m.status,
                                          "error": m.last_error} for m in mails]}


def _mail_out(m: OutboundMail) -> dict:
    return {"id": m.id, "kind": m.kind, "period": m.period, "to": m.to_email, "subject": m.subject,
            "contact_status": m.contact_status, "issues": m.issue_count, "status": m.status,
            "attempts": m.attempts, "last_error": m.last_error, "created_at": m.created_at,
            "sent_at": m.sent_at, "next_attempt_at": m.next_attempt_at}


def _run_out(r: DigestRun) -> dict:
    return {"kind": r.kind, "period": r.period, "run": r.run, "actor": r.actor, "built_at": r.built_at,
            "mails": r.mails, "issues": r.issues, "held": r.held}


async def _mail_page(session: AsyncSession, cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
    key = decode_cursor(cursor, "mails", ("datetime", "uuid"))
    stmt = select(OutboundMail)
    if key is not None:
        stmt = stmt.where(after((OutboundMail.created_at, OutboundMail.id), key))
    rows = (await session.scalars(stmt.order_by(OutboundMail.created_at.desc(), OutboundMail.id.desc())
                                  .limit(limit + 1))).all()
    items, nxt = page_of(rows, limit, "mails", lambda m: (m.created_at, m.id))
    return [_mail_out(m) for m in items], nxt


@admin.get("/mail/outbox")
async def mail_outbox(session: AsyncSession = Depends(db.session)) -> dict:
    """Mail settings plus the first page of mails and digest runs (more via the paged endpoints)."""
    mails, mails_next = await _mail_page(session, None, 50)
    runs, runs_next = await _admin_page(session, DigestRun, DigestRun.built_at, None, 20, "runs")
    return {
        "transport": settings.mail_transport,
        "auto_send": settings.digest_auto_send, "daily_at": settings.digest_daily_at,
        "monthly_day": settings.digest_monthly_day, "timezone": settings.digest_timezone,
        "mails": mails, "mails_next_cursor": mails_next,
        "runs": [_run_out(r) for r in runs], "runs_next_cursor": runs_next,
    }


@admin.get("/mail/outbox/mails")
async def mail_outbox_mails(cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                            session: AsyncSession = Depends(db.session)) -> dict:
    items, nxt = await _mail_page(session, cursor, limit)
    return {"items": items, "next_cursor": nxt}


@admin.get("/digests/runs")
async def digest_runs(cursor: str | None = Query(None, max_length=512), limit: int = Query(20, ge=1, le=100),
                      session: AsyncSession = Depends(db.session)) -> dict:
    rows, nxt = await _admin_page(session, DigestRun, DigestRun.built_at, cursor, limit, "runs")
    return {"items": [_run_out(r) for r in rows], "next_cursor": nxt}


@admin.post("/mail/{mail_id}/retry")
async def mail_retry(mail_id: uuid.UUID, session: AsyncSession = Depends(db.session)) -> dict:
    mail = await session.get(OutboundMail, mail_id)
    if mail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such mail")
    if mail.status == "sent":
        raise HTTPException(status.HTTP_409_CONFLICT, "Already sent")
    mail.status, mail.attempts, mail.next_attempt_at, mail.last_error = "queued", 0, utcnow(), None
    await session.commit()
    return {"id": mail.id, "status": mail.status}


app.include_router(admin)
app.include_router(router)
