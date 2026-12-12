"""Public region pages: India, state, district, city / town (and city authorities such as GBA) and ward.

Regions are keyed by the directory's agency codes (IN-29, DIST-29-bengaluruurban, ULB-802563, GBA, GBA-5) and
W-<ward id>, so a region page and the offices that answer for it share one identifier. Each issue carries its
state / district / city codes (indexed), so every page is one indexed aggregate at any scale.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .boundaries import LGD_STATES
from .directory import district_agency_code, state_code_for
from .models import Agency, Area, Ward

INDIA = "IN"
_BODY_KINDS = ("city_corporation", "municipality")


# --------------------------------------------------------------------------- assigning issues to regions
async def refresh(session: AsyncSession, issue_ids: list | None = None) -> int:
    """Recompute the region codes of issues (all, or the given ones) from their ward, or their area when the
    point is outside every ward. Idempotent; only changed rows are written."""
    scope = "AND i.id = ANY(:ids)" if issue_ids is not None else ""
    params: dict[str, Any] = {"ids": issue_ids} if issue_ids is not None else {}
    changed = (await session.execute(text(f"""
        UPDATE issues i SET region_state = c.sc, region_district = c.dc, region_body = c.bc
        FROM (
            SELECT i.id, w.state_code AS sc,
                   'DIST-' || w.state_code || '-' || left(regexp_replace(lower(w.district), '[^a-z0-9]+', '', 'g'), 40)
                       AS dc,
                   COALESCE((SELECT a.code FROM agencies a WHERE a.code = w.body_code),
                            'ULB-' || w.body_code) AS bc
            FROM issues i JOIN wards w ON w.id = i.ward_id
            WHERE w.state_code IS NOT NULL {scope}
        ) c
        WHERE i.id = c.id
          AND (i.region_state, i.region_district, i.region_body) IS DISTINCT FROM (c.sc, c.dc, c.bc)"""),
        params)).rowcount or 0
    # outside every ward (rural, or a state without ward data): the district of the nearest known locality
    areas = (await session.scalars(select(Area))).all()
    for area in areas:
        sc = state_code_for(area.state)
        dc = district_agency_code(sc, area.district) if sc else None
        changed += (await session.execute(text(f"""
            UPDATE issues i SET region_state = :sc, region_district = :dc, region_body = NULL
            WHERE i.ward_id IS NULL AND i.area_id = :area {scope}
              AND (i.region_state, i.region_district, i.region_body) IS DISTINCT FROM (:sc, :dc, NULL)"""),
            {"sc": sc, "dc": dc, "area": area.id, **params})).rowcount or 0
    return changed


# --------------------------------------------------------------------------- resolving a region code
@dataclass
class Region:
    code: str
    level: str                 # country | state | district | authority | city | ward
    name: str
    filter_sql: str            # condition on issues i
    params: dict[str, Any]
    state_code: str | None = None
    agency: Agency | None = None
    ward: Ward | None = None


def _district_name(agency_name: str) -> str:
    return re.sub(r"^District Administration,\s*", "", agency_name)


def _city_name(agency: Agency) -> str:
    return agency.name


async def resolve(session: AsyncSession, code: str) -> Region | None:
    if code == INDIA:
        return Region(INDIA, "country", "India", "TRUE", {})
    if m := re.fullmatch(r"W-(\d+)", code):
        ward = await session.get(Ward, int(m.group(1)))
        if ward is None:
            return None
        name = f"Ward {ward.number}" + (f" · {ward.name}" if ward.name and ward.name != ward.number else "")
        return Region(code, "ward", name, "i.ward_id = :ward", {"ward": ward.id}, ward.state_code, ward=ward)
    agency = await session.scalar(select(Agency).where(Agency.code == code))
    if m := re.fullmatch(r"IN-(\d+)", code):
        if m.group(1) not in LGD_STATES:
            return None
        return Region(code, "state", LGD_STATES[m.group(1)], "i.region_state = :sc", {"sc": m.group(1)},
                      m.group(1), agency)
    if agency is None:
        return None
    if agency.kind == "district":
        return Region(code, "district", _district_name(agency.name), "i.region_district = :c", {"c": code},
                      agency.state_code, agency)
    if agency.kind == "authority":
        return Region(code, "authority", agency.name,
                      "i.region_body IN (SELECT code FROM agencies WHERE parent_code = :c)", {"c": code},
                      agency.state_code, agency)
    if agency.kind in _BODY_KINDS:
        return Region(code, "city", _city_name(agency), "i.region_body = :c", {"c": code}, agency.state_code,
                      agency)
    return None


async def _crumb(session: AsyncSession, code: str | None) -> dict | None:
    if not code:
        return None
    r = await resolve(session, code)
    return {"code": r.code, "level": r.level, "name": r.name} if r else None


async def breadcrumbs(session: AsyncSession, r: Region) -> list[dict]:
    """India > state > district > (authority) > city > ward."""
    trail: list[str | None] = [INDIA]
    if r.level == "country":
        return []
    if r.state_code:
        trail.append(f"IN-{r.state_code}")
    if r.level in ("city", "authority", "ward"):
        ward = r.ward or await session.scalar(select(Ward).where(
            Ward.current, Ward.body_code.in_([r.code, r.code.removeprefix("ULB-")])).limit(1))
        if r.level == "authority":
            ward = await session.scalar(select(Ward).join(Agency, Agency.code == Ward.body_code).where(
                Ward.current, Agency.parent_code == r.code).limit(1))
        if ward is not None and ward.state_code:
            trail.append(district_agency_code(ward.state_code, ward.district))
        body_code = None
        if r.level == "ward" and r.ward is not None and r.ward.body_code:
            body = await session.scalar(select(Agency).where(
                Agency.code.in_([r.ward.body_code, f"ULB-{r.ward.body_code}"])))
            body_code = body.code if body else None
        elif r.level == "city":
            body_code = r.code
        if body_code:
            parent = await session.scalar(select(Agency.parent_code).where(Agency.code == body_code))
            if parent and not parent.startswith("IN-"):
                trail.append(parent)          # a city authority above corporations (GBA)
            if r.level == "ward":
                trail.append(body_code)
    out = [c for c in [await _crumb(session, code) for code in dict.fromkeys(trail)] if c]
    return [c for c in out if c["code"] != r.code]


# --------------------------------------------------------------------------- the page
async def page(session: AsyncSession, r: Region, lang: str = "en") -> dict[str, Any]:
    where, p = r.filter_sql, r.params
    stats = (await session.execute(text(f"""
        SELECT count(*) FILTER (WHERE status <> 'withdrawn') AS issues,
               count(*) FILTER (WHERE status = 'open') AS open,
               count(*) FILTER (WHERE status = 'resolved') AS resolved,
               count(*) FILTER (WHERE status = 'open' AND severity = 'high') AS open_high_severity,
               coalesce(sum(reporters_count) FILTER (WHERE status <> 'withdrawn'), 0) AS reports,
               coalesce(sum(reopened_count), 0) AS reopened,
               count(*) FILTER (WHERE status = 'open' AND created_at < now() - interval '30 days')
                   AS open_over_30_days,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM resolved_at - created_at) / 86400)
                   FILTER (WHERE status = 'resolved') AS median_days_to_resolve
        FROM issues i WHERE {where}"""), p)).one()
    by_category = [dict(row._mapping) for row in await session.execute(text(f"""
        SELECT c.id, c.name_en, c.names, g.open, g.resolved
        FROM (SELECT i.category_id, count(*) FILTER (WHERE i.status = 'open') AS open,
                     count(*) FILTER (WHERE i.status = 'resolved') AS resolved, count(*) AS n
              FROM issues i WHERE {where} AND i.status <> 'withdrawn' GROUP BY i.category_id) g
        JOIN categories c ON c.id = g.category_id
        ORDER BY g.n DESC, c.sort_order"""), p)]
    months = [dict(row._mapping) for row in await session.execute(text(f"""
        WITH now_ist AS (SELECT date_trunc('month', now() AT TIME ZONE 'Asia/Kolkata') AS m),
             m AS (SELECT generate_series(n.m - interval '11 months', n.m, interval '1 month') AS month
                   FROM now_ist n)
        SELECT to_char(m.month, 'YYYY-MM') AS month,
               (SELECT count(*) FROM issues i WHERE {where} AND i.status <> 'withdrawn'
                  AND date_trunc('month', i.created_at AT TIME ZONE 'Asia/Kolkata') = m.month) AS reported,
               (SELECT count(*) FROM issues i WHERE {where} AND i.status = 'resolved'
                  AND date_trunc('month', i.resolved_at AT TIME ZONE 'Asia/Kolkata') = m.month) AS resolved
        FROM m ORDER BY m.month"""), p)]
    oldest_open = [dict(row._mapping) for row in await session.execute(text(f"""
        SELECT i.id, 'AAS-' || lpad(i.number::text, 5, '0') AS code, i.title, i.titles, i.category_id,
               i.severity, i.reporters_count, i.address, i.created_at,
               floor(extract(epoch FROM now() - i.created_at) / 86400)::int AS days_open
        FROM issues i WHERE {where} AND i.status = 'open'
        ORDER BY i.created_at LIMIT 5"""), p)]
    for row in oldest_open:
        row["title"] = (row.pop("titles") or {}).get(lang) or row["title"]
    issues, resolved = stats.issues or 0, stats.resolved or 0
    return {
        "code": r.code, "level": r.level, "name": r.name, "state_code": r.state_code,
        "breadcrumbs": await breadcrumbs(session, r),
        "office": {"name": r.agency.name, "website": r.agency.website, "helpline": r.agency.helpline}
                  if r.agency is not None and r.level != "state" else None,
        "totals": {"issues": issues, "open": stats.open or 0, "resolved": resolved,
                   "open_high_severity": stats.open_high_severity or 0, "reports": stats.reports,
                   "reopened": stats.reopened, "open_over_30_days": stats.open_over_30_days or 0,
                   "resolution_rate": round(100 * resolved / issues) if issues else None,
                   "median_days_to_resolve": round(stats.median_days_to_resolve, 1)
                   if stats.median_days_to_resolve is not None else None},
        "by_category": [{"id": c["id"], "name": (c["names"] or {}).get(lang) or c["name_en"], "open": c["open"],
                         "resolved": c["resolved"]} for c in by_category],
        "months": months,
        "oldest_open": oldest_open,
        "children": await children(session, r),
    }


_CHILD_STATS = """count(*) FILTER (WHERE i.status = 'open') AS open,
                  count(*) FILTER (WHERE i.status = 'resolved') AS resolved,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM i.resolved_at - i.created_at) / 86400)
                      FILTER (WHERE i.status = 'resolved') AS median_days,
                  floor(max(extract(epoch FROM now() - i.created_at) / 86400) FILTER (WHERE i.status = 'open'))::int
                      AS oldest_open_days"""


def _child(code: str, level: str, name: str, row) -> dict:
    median = row.median_days
    return {"code": code, "level": level, "name": name, "open": row.open, "resolved": row.resolved,
            "median_days_to_resolve": round(median, 1) if median is not None else None,
            "oldest_open_days": row.oldest_open_days}


async def children(session: AsyncSession, r: Region) -> dict[str, list[dict]]:
    """The regions one level down that have complaints, most open first."""
    where, p = r.filter_sql, r.params
    out: dict[str, list[dict]] = {}

    async def grouped(column: str) -> list:
        return list(await session.execute(text(f"""
            SELECT {column} AS key, {_CHILD_STATS} FROM issues i
            WHERE {where} AND i.status <> 'withdrawn' AND {column} IS NOT NULL
            GROUP BY {column} ORDER BY count(*) FILTER (WHERE i.status = 'open') DESC, count(*) DESC
            LIMIT 200"""), p))

    async def names(codes: list[str]) -> dict[str, Agency]:
        return {a.code: a for a in await session.scalars(select(Agency).where(Agency.code.in_(codes)))}

    if r.level == "country":
        out["states"] = [_child(f"IN-{row.key}", "state", LGD_STATES.get(row.key, row.key), row)
                         for row in await grouped("i.region_state")]
    if r.level in ("state",):
        rows = await grouped("i.region_district")
        agencies = await names([row.key for row in rows])
        out["districts"] = [_child(row.key, "district", _district_name(agencies[row.key].name)
                                   if row.key in agencies else row.key, row) for row in rows]
    if r.level in ("state", "district", "authority"):
        rows = await grouped("i.region_body")
        agencies = await names([row.key for row in rows])
        out["cities"] = [_child(row.key, "city", agencies[row.key].name if row.key in agencies else row.key, row)
                         for row in rows]
    if r.level == "city":
        rows = await grouped("i.ward_id")
        wards = {w.id: w for w in await session.scalars(select(Ward).where(Ward.id.in_([row.key for row in rows])))}
        out["wards"] = [_child(f"W-{row.key}", "ward", f"Ward {wards[row.key].number}"
                               + (f" · {wards[row.key].name}" if wards[row.key].name != wards[row.key].number
                                  else ""), row) for row in rows if row.key in wards]
    return out


async def search(session: AsyncSession, q: str, limit: int = 12) -> list[dict]:
    """Find a state, district or city by name; places with complaints first."""
    q = q.strip()
    if len(q) < 2:
        return []
    states = [{"code": f"IN-{c}", "level": "state", "name": n, "state": n}
              for c, n in LGD_STATES.items() if q.lower() in n.lower()]
    rows = await session.execute(text("""
        SELECT a.code, a.kind, a.name, a.state_code,
               (SELECT count(*) FROM issues i WHERE i.region_body = a.code OR i.region_district = a.code
                   OR (a.kind = 'authority' AND i.region_body IN (SELECT code FROM agencies WHERE parent_code = a.code))
               ) AS issues
        FROM agencies a
        WHERE a.active AND a.kind IN ('district', 'city_corporation', 'municipality', 'authority')
          AND a.name ILIKE :q
        ORDER BY issues DESC, length(a.name), a.name LIMIT :limit"""), {"q": f"%{q}%", "limit": limit})
    level = {"district": "district", "authority": "authority"}
    found = [{"code": row.code, "level": level.get(row.kind, "city"),
              "name": _district_name(row.name) if row.kind == "district" else row.name,
              "state": LGD_STATES.get(row.state_code or "", ""), "issues": row.issues} for row in rows]
    return (states + found)[:limit]
