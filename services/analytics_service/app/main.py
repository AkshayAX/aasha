"""analytics-service: read-only statistics for the public dashboard and CSV export.

Reads issue-service tables directly with SQL (read-only). In production this would point at a
read replica or a warehouse fed by events; the API would not change.
"""
import csv
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Database


class Settings(BaseServiceSettings):
    service_name: str = "analytics-service"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await db.dispose()


app = create_app(settings, title="Aasha analytics-service", lifespan=lifespan,
                 ready_checks={"database": db.ping})
router = APIRouter(prefix="/api/analytics")


class Filters:
    """Shared query filters -> (SQL WHERE fragment, params)."""

    def __init__(
        self,
        state: str | None = None,
        district: str | None = None,
        city: str | None = None,
        area_id: int | None = None,
        category: str | None = None,
        days: int | None = Query(None, ge=1, le=3650),
        mine: bool = False,
        user: CurrentUser | None = Depends(optional_user),
    ) -> None:
        if mine and user is None:
            raise HTTPException(401, "Login required for 'reported by me'")
        clauses, params = ["i.status <> 'withdrawn'"], {}
        for col, val in (("a.state", state), ("a.district", district), ("a.city", city),
                         ("i.area_id", area_id), ("i.category_id", category)):
            if val is not None:
                key = col.replace(".", "_")
                clauses.append(f"{col} = :{key}")
                params[key] = val
        if days:
            clauses.append("i.created_at >= now() - make_interval(days => :days)")
            params["days"] = days
        if mine:
            clauses.append("i.id IN (SELECT issue_id FROM reports WHERE user_id = :uid AND deleted_at IS NULL)")
            params["uid"] = user.id
        self.where = " AND ".join(clauses)
        self.params = params


BASE = "FROM issues i LEFT JOIN areas a ON a.id = i.area_id JOIN categories c ON c.id = i.category_id"


async def rows(session: AsyncSession, sql: str, params: dict) -> list[dict]:
    return [dict(r) for r in (await session.execute(text(sql), params)).mappings().all()]


@router.get("/filters")
async def filter_options(session: AsyncSession = Depends(db.session)) -> dict:
    areas = await rows(
        session, "SELECT id, name, city, district, state FROM areas ORDER BY state, district, city, name", {})
    cats = await rows(session, "SELECT id, name_en, names, icon FROM categories ORDER BY sort_order", {})
    states: dict[str, dict] = {}
    for a in areas:
        st = states.setdefault(a["state"], {"state": a["state"], "districts": {}})
        st["districts"].setdefault(a["district"], set()).add(a["city"])
    return {
        "states": [{"state": s["state"], "districts": [{"district": d, "cities": sorted(c)}
                                                       for d, c in sorted(s["districts"].items())]}
                   for s in states.values()],
        "areas": areas,
        "categories": cats,
    }


@router.get("/summary")
async def summary(f: Filters = Depends(), session: AsyncSession = Depends(db.session)) -> dict:
    totals = (await rows(session, f"""
        SELECT count(*) AS issues,
               count(*) FILTER (WHERE i.status = 'open') AS open,
               count(*) FILTER (WHERE i.status = 'resolved') AS resolved,
               coalesce(sum(i.reporters_count), 0) AS reports,
               coalesce(sum(i.reopened_count), 0) AS reopened,
               round(avg(extract(epoch FROM (i.resolved_at - i.created_at)) / 3600)
                     FILTER (WHERE i.status = 'resolved')::numeric, 1) AS avg_resolution_hours,
               count(*) FILTER (WHERE i.severity = 'high' AND i.status = 'open') AS open_high_severity
        {BASE} WHERE {f.where}""", f.params))[0]
    totals["citizens"] = (await rows(session, f"""
        SELECT count(DISTINCT r.user_id) AS n FROM reports r JOIN issues i ON i.id = r.issue_id
        LEFT JOIN areas a ON a.id = i.area_id WHERE r.deleted_at IS NULL AND {f.where}""", f.params))[0]["n"]
    totals["resolution_rate"] = round(100 * totals["resolved"] / totals["issues"], 1) if totals["issues"] else 0.0
    by_category = await rows(session, f"""
        SELECT c.id, c.name_en, c.names, c.icon,
               count(*) FILTER (WHERE i.status = 'open') AS open,
               count(*) FILTER (WHERE i.status = 'resolved') AS resolved,
               coalesce(sum(i.reporters_count), 0) AS reports
        {BASE} WHERE {f.where} GROUP BY c.id ORDER BY c.sort_order""",
        f.params)
    by_region = await rows(session, f"""
        SELECT coalesce(a.state, 'Unmapped') AS state, coalesce(a.city, 'Unmapped') AS city,
               coalesce(a.name, 'Unmapped') AS area, a.id AS area_id,
               count(*) FILTER (WHERE i.status = 'open') AS open,
               count(*) FILTER (WHERE i.status = 'resolved') AS resolved,
               coalesce(sum(i.reporters_count), 0) AS reports
        {BASE} WHERE {f.where} GROUP BY a.state, a.city, a.name, a.id ORDER BY open DESC, reports DESC LIMIT 15""",
        f.params)
    by_state = await rows(session, f"""
        SELECT coalesce(a.state, 'Unmapped') AS state,
               count(*) FILTER (WHERE i.status = 'open') AS open,
               count(*) FILTER (WHERE i.status = 'resolved') AS resolved
        {BASE} WHERE {f.where} GROUP BY a.state ORDER BY count(*) DESC""", f.params)
    return {"totals": totals, "by_category": by_category, "by_region": by_region, "by_state": by_state,
            "generated_at": datetime.now(UTC)}


@router.get("/timeseries")
async def timeseries(f: Filters = Depends(), window: int = Query(60, ge=7, le=365),
                     session: AsyncSession = Depends(db.session)) -> list[dict]:
    params = {**f.params, "window": window}
    return await rows(session, f"""
        WITH days AS (SELECT generate_series(current_date - (:window - 1), current_date, interval '1 day')::date AS day)
        SELECT d.day,
               (SELECT count(*) {BASE} WHERE {f.where} AND i.created_at::date = d.day) AS reported,
               (SELECT count(*) {BASE} WHERE {f.where} AND i.resolved_at::date = d.day) AS resolved
        FROM days d ORDER BY d.day""", params)


EXPORT_COLUMNS = ["code", "category", "title", "status", "severity", "reporters_count", "resolved_votes",
                  "unresolved_votes", "reopened_count", "area", "city", "district", "state", "lat", "lng",
                  "created_at", "last_reported_at", "resolved_at", "first_reported_by"]


def _csv_line(row) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerow(row)
    return buf.getvalue()


async def _export_rows(f: Filters) -> AsyncIterator[str]:
    """Streams every matching issue from a server-side cursor in batches, so memory stays flat for any size.
    The session is opened here (not via Depends) because it must stay open while the response body streams."""
    yield _csv_line(EXPORT_COLUMNS)
    async with db.session_factory() as session:
        result = await session.stream(text(f"""
            SELECT 'AAS-' || lpad(i.number::text, 5, '0') AS code, c.name_en AS category, i.title, i.status,
                   i.severity, i.reporters_count, i.resolved_votes, i.unresolved_votes, i.reopened_count,
                   a.name AS area, a.city, a.district, a.state, round(i.lat::numeric, 5) AS lat,
                   round(i.lng::numeric, 5) AS lng, i.created_at, i.last_reported_at, i.resolved_at,
                   i.created_by_nick AS first_reported_by
            {BASE} WHERE {f.where} ORDER BY i.created_at DESC, i.id DESC""").execution_options(yield_per=1000),
            f.params)
        async for row in result:
            yield _csv_line(row)


@router.get("/export.csv")
async def export_csv(f: Filters = Depends()) -> StreamingResponse:
    """Every issue matching the filters, for journalists / content creators. Only public fields (nicknames,
    never phones or names)."""
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return StreamingResponse(_export_rows(f), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="aasha-issues-{stamp}.csv"'})


app.include_router(router)
