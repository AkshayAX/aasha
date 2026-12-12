"""Ward boundary datasets: registry, fetch (pinned + checksummed) and versioned load into PostGIS.

Pipeline (the usual production shape for reference geodata):

    fetch    download the exact file pinned below; refuse it if its SHA-256 differs (upstream changed:
             review the new file, then update the pin on purpose)
    stage    read the GeoParquet file and COPY rows into a temporary table
    publish  in SQL: repair geometry (ST_MakeValid), keep polygons only, drop empties and duplicates,
             insert as a NEW dataset version, retire the previous version of the same dataset
    assign   give issues without a ward their ward; re-check only OPEN issues whose ward was retired.
             Resolved/withdrawn issues keep the ward they were filed in.

Usage: `python -m app.cli boundaries fetch|load|status` (or `make boundaries`).
"""
from __future__ import annotations

import hashlib
import logging
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

log = logging.getLogger(__name__)

# LGD (= Census 2011) state codes -> canonical names. Source files spell states many ways.
LGD_STATES = {
    "1": "Jammu and Kashmir", "2": "Himachal Pradesh", "3": "Punjab", "4": "Chandigarh", "5": "Uttarakhand",
    "6": "Haryana", "7": "Delhi", "8": "Rajasthan", "9": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "27": "Maharashtra", "28": "Andhra Pradesh",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Ladakh",
    "38": "Dadra and Nagar Haveli and Daman and Diu",
}

Row = dict[str, Any]


@dataclass(frozen=True)
class Dataset:
    key: str
    title: str
    url: str
    file: str
    sha256: str
    version: str                 # source snapshot date
    licence: str
    attribution: str
    source_url: str
    priority: int                # higher wins where layers overlap
    geometry_column: str
    columns: tuple[str, ...]
    state_column: str | None     # holds the LGD state code, for --states filtering
    to_ward: Callable[[Row], Row | None] = field(repr=False)  # source row -> ward fields (None = skip)


def _clean(value: Any) -> str | None:
    s = str(value).strip() if value is not None else ""
    return s or None


def _gba_2025(r: Row) -> Row | None:
    corp, number = _clean(r["Corporation"]), _clean(r["ward_id"])
    if not (corp and number):
        return None
    return {
        "external_id": f"{_clean(r['corporation_id'])}-{number}", "number": number,
        "name": _clean(r["ward_name"]) or f"Ward {number}",
        "names": {"kn": kn} if (kn := _clean(r["ward_name_kn"])) else None,
        "body": f"Bengaluru {corp} City Corporation", "body_code": f"GBA-{_clean(r['corporation_id'])}",
        "zone": _clean(r["zone_name"]), "district": "Bengaluru Urban", "district_code": "572",
        "state": "Karnataka", "state_code": "29", "lgd_code": None,
    }


# ULBs whose SBM wards are out of date and covered by a newer city layer.
SBM_SUPERSEDED_ULBS = {"803162": "gba_wards_2025"}  # BBMP's old 198-ward map -> GBA 2025 (369 wards)


def _sbm(r: Row) -> Row | None:
    ulb, number = _clean(r["ulbcode"]), _clean(r["wardcode"])
    if not (ulb and number) or ulb in SBM_SUPERSEDED_ULBS:
        return None
    state_code = _clean(r["statecode"])
    state = LGD_STATES.get(state_code or "") or (_clean(r["statename"]) or "Unknown").title()
    return {
        "external_id": f"{ulb}-{number}", "number": number,
        "name": _clean(r["wardname"]) or f"Ward {number}", "names": None,
        "body": _clean(r["ulbname"]) or ulb, "body_code": ulb, "zone": None,
        "district": (_clean(r["districtname"]) or "Unknown").title(), "district_code": _clean(r["districtcode"]),
        "state": state, "state_code": state_code, "lgd_code": None,
    }


DATASETS: dict[str, Dataset] = {d.key: d for d in (
    Dataset(
        key="gba_wards_2025", title="Greater Bengaluru wards (2025 delimitation, 369 wards, 5 corporations)",
        url="https://data.bharatlas.com/admin/wards-bengaluru-gba/wards_bengaluru_gba.61db3a4a.parquet",
        file="wards_bengaluru_gba.parquet",
        sha256="de1435b5c00e63edc93bc9baec285230b000ec90f1944365f0a7716b9e1473c0",
        version="2026-05-26", licence="CC0-1.0",
        attribution="Greater Bengaluru Authority via OpenCity (Oorvani Foundation), compiled by bharatlas.com",
        source_url="https://data.opencity.in/dataset/gba-wards-delimitation-2025",
        priority=10, geometry_column="geom",
        columns=("Corporation", "corporation_id", "ward_id", "ward_name", "ward_name_kn", "zone_name"),
        state_column=None, to_ward=_gba_2025,
    ),
    Dataset(
        key="sbm_wards", title="Urban wards, all India (Swachh Bharat Mission - Urban)",
        url="https://data.bharatlas.com/boundaries/sbm-wards/SBM_Wards.parquet",
        file="SBM_Wards.parquet",
        sha256="760381224a0463efb008480e10219adf9c71d9111a41da51e38cff26eb8286f0",
        version="2026-11-15", licence="CC0-1.0",
        attribution="Swachh Bharat Mission (Urban), compiled by bharatlas.com",
        source_url="https://bharatlas.com/view/sbm_wards",
        priority=0, geometry_column="geometry",
        columns=("statename", "statecode", "districtname", "districtcode", "ulbname", "ulbcode", "wardname",
                 "wardcode"),
        state_column="statecode", to_ward=_sbm,
    ),
)}


def dataset(key: str) -> Dataset:
    if key not in DATASETS:
        raise SystemExit(f"unknown boundary dataset {key!r}; known: {', '.join(DATASETS)}")
    return DATASETS[key]


# --------------------------------------------------------------------------- fetch
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


async def fetch(ds: Dataset, directory: Path) -> Path:
    """Download the pinned file (once) and verify its checksum."""
    path = directory / ds.file

    def cached() -> bool:
        directory.mkdir(parents=True, exist_ok=True)
        return path.exists() and sha256_of(path) == ds.sha256

    if await run_in_threadpool(cached):
        return path
    part = path.with_suffix(path.suffix + ".part")
    log.info("downloading %s", ds.url)
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), follow_redirects=True) as client, \
            client.stream("GET", ds.url) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            async for chunk in r.aiter_bytes(1 << 20):
                f.write(chunk)
    got = await run_in_threadpool(sha256_of, part)
    if got != ds.sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{ds.key}: checksum mismatch (expected {ds.sha256[:12]}..., got {got[:12]}...). "
                           "The upstream file changed: review it, then update the pin in app/boundaries.py.")
    os.replace(part, path)
    return path


# --------------------------------------------------------------------------- stage + publish
_STAGE_COLUMNS = ("external_id", "number", "name", "names", "body", "body_code", "zone", "district",
                  "district_code", "state", "state_code", "lgd_code", "wkb")


def read_rows(ds: Dataset, path: Path, states: set[str] | None) -> tuple[list[tuple], Counter]:
    """GeoParquet (WKB geometry) -> staging tuples. Runs in a worker thread."""
    import json

    import pyarrow.parquet as pq

    stats: Counter = Counter()
    filters = [(ds.state_column, "in", sorted(states))] if states and ds.state_column else None
    table = pq.read_table(path, columns=[*ds.columns, ds.geometry_column], filters=filters)
    stats["other_state"] = pq.ParquetFile(path).metadata.num_rows - table.num_rows  # filtered at read time
    out: list[tuple] = []
    for r in table.to_pylist():
        stats["read"] += 1
        wkb = r.get(ds.geometry_column)
        ward = ds.to_ward(r) if wkb else None
        if ward is None:
            stats["skipped"] += 1
            continue
        if states and ward["state_code"] not in states:
            stats["other_state"] += 1
            continue
        names = json.dumps(ward["names"], ensure_ascii=False) if ward["names"] else None
        out.append((*(ward[c] for c in _STAGE_COLUMNS[:3]), names, *(ward[c] for c in _STAGE_COLUMNS[4:-1]),
                    bytes(wkb)))
    return out, stats


async def _stage(session: AsyncSession, rows: list[tuple]) -> None:
    await session.execute(text("""
        CREATE TEMP TABLE ward_staging (
            external_id text, number text, name text, names text, body text, body_code text, zone text,
            district text, district_code text, state text, state_code text, lgd_code text, wkb bytea
        ) ON COMMIT DROP"""))
    raw = await (await session.connection()).get_raw_connection()
    await raw.driver_connection.copy_records_to_table("ward_staging", records=rows, columns=list(_STAGE_COLUMNS))


def _covers(loaded: str | None, wanted: str | None) -> bool:
    """Was this file loaded for (at least) these states? NULL means every state."""
    if loaded is None:
        return True
    return wanted is not None and set(wanted.split(",")) <= set(loaded.split(","))


async def load(session: AsyncSession, ds: Dataset, path: Path, states: set[str] | None = None) -> dict:
    """Publish `path` as a new version of `ds` in one transaction. Idempotent for an unchanged file."""
    digest = await run_in_threadpool(sha256_of, path)
    if digest != ds.sha256:
        raise RuntimeError(f"{ds.key}: {path.name} does not match the pinned checksum; run `fetch` again")
    wanted = None if not ds.state_column or states is None else ",".join(sorted(states))
    existing = (await session.execute(text(
        "SELECT id, retired_at, states FROM boundary_datasets WHERE key = :k AND sha256 = :s "
        "ORDER BY retired_at IS NULL DESC, id DESC LIMIT 1"), {"k": ds.key, "s": digest})).first()
    if existing and existing.retired_at is None and _covers(existing.states, wanted):
        return {"dataset": ds.key, "status": "already loaded", "dataset_id": existing.id,
                "states": existing.states or "all"}

    rows, stats = await run_in_threadpool(read_rows, ds, path, states)
    await _stage(session, rows)
    stats["invalid_repaired"] = await session.scalar(text(
        "SELECT count(*) FROM ward_staging WHERE NOT ST_IsValid(ST_GeomFromWKB(wkb, 4326))")) or 0

    old_ids = [r[0] for r in await session.execute(text(
        "SELECT id FROM boundary_datasets WHERE key = :k AND retired_at IS NULL"), {"k": ds.key})]
    if existing and existing.retired_at is not None and existing.states == wanted:  # re-activating an old file
        await session.execute(text("DELETE FROM boundary_datasets WHERE id = :i"), {"i": existing.id})
    dataset_id = await session.scalar(text("""
        INSERT INTO boundary_datasets (key, title, version, source_url, licence, attribution, sha256, states,
                                       feature_count)
        VALUES (:key, :title, :version, :source_url, :licence, :attribution, :sha256, :states, 0) RETURNING id"""),
        {"key": ds.key, "title": ds.title, "version": ds.version, "source_url": ds.source_url,
         "licence": ds.licence, "attribution": ds.attribution, "sha256": digest, "states": wanted})

    # Repair, keep polygonal parts, drop empties; for duplicate keys keep the largest polygon.
    loaded = (await session.execute(text("""
        INSERT INTO wards (dataset_id, external_id, number, name, names, body, body_code, zone, district,
                           district_code, state, state_code, lgd_code, priority, current, geom)
        SELECT DISTINCT ON (external_id)
               :dataset_id, external_id, left(number, 16), left(name, 160), names::json, left(body, 160),
               body_code, zone, district, district_code, state, state_code, lgd_code, :priority, true, geom
        FROM (SELECT s.*, ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromWKB(s.wkb, 4326)), 3)) AS geom
              FROM ward_staging s) fixed
        WHERE NOT ST_IsEmpty(geom)
        ORDER BY external_id, ST_Area(geom) DESC"""), {"dataset_id": dataset_id, "priority": ds.priority})).rowcount
    stats["duplicates_dropped"] = len(rows) - loaded
    await session.execute(text("UPDATE boundary_datasets SET feature_count = :n WHERE id = :i"),
                          {"n": loaded, "i": dataset_id})
    if old_ids:
        await session.execute(text("UPDATE wards SET current = false WHERE dataset_id = ANY(:ids)"), {"ids": old_ids})
        await session.execute(text("UPDATE boundary_datasets SET retired_at = now() WHERE id = ANY(:ids)"),
                              {"ids": old_ids})
    assigned = await assign_issues(session)
    by_state = dict((await session.execute(text(
        "SELECT state, count(*) FROM wards WHERE dataset_id = :i GROUP BY state ORDER BY 2 DESC"),
        {"i": dataset_id})).all())
    await session.commit()
    return {"dataset": ds.key, "status": "loaded", "dataset_id": dataset_id, "wards": loaded,
            "retired_versions": old_ids, "issues_assigned": assigned, "by_state": by_state, **stats}


async def assign_issues(session: AsyncSession) -> int:
    """Issues with no ward get one; OPEN issues whose ward was retired move to the current map.
    Resolved and withdrawn issues keep the ward they were filed in."""
    result = await session.execute(text("""
        UPDATE issues i SET ward_id = c.ward_id
        FROM (
            SELECT x.id, (SELECT w.id FROM wards w
                          WHERE w.current AND ST_Covers(w.geom, ST_SetSRID(ST_MakePoint(x.lng, x.lat), 4326))
                          ORDER BY w.priority DESC, w.id DESC LIMIT 1) AS ward_id
            FROM issues x
            WHERE x.ward_id IS NULL
               OR (x.status = 'open' AND x.ward_id IN (SELECT id FROM wards WHERE NOT current))
        ) c
        WHERE i.id = c.id AND i.ward_id IS DISTINCT FROM c.ward_id"""))
    return result.rowcount or 0


async def status(session: AsyncSession) -> list[dict]:
    rows = await session.execute(text("""
        SELECT key, version, licence, feature_count, imported_at, retired_at FROM boundary_datasets
        ORDER BY key, imported_at DESC"""))
    return [dict(r._mapping) for r in rows]
