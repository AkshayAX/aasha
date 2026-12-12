"""Ward boundaries: versioned load (repair, dedupe, filter), point-in-ward routing, history on redraws."""
import struct
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app import boundaries
from app.main import db

from .conftest import KENGERI

LAT, LNG = KENGERI
D = 0.01  # ~1.1 km


def square(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def wkb_polygon(ring: list[tuple[float, float]]) -> bytes:
    """WKB (little-endian) Polygon with one ring; coordinates are (lng, lat)."""
    return struct.pack("<BII", 1, 3, 1) + struct.pack("<I", len(ring)) + b"".join(
        struct.pack("<dd", x, y) for x, y in ring)


WARD_A = square(LNG - D, LAT - D, LNG + D, LAT + D)          # contains Kengeri
WARD_B = square(LNG + D, LAT - D, LNG + 3 * D, LAT + D)      # east of it
BOWTIE = [(LNG - 3 * D, LAT - D), (LNG - D, LAT + D), (LNG - D, LAT - D), (LNG - 3 * D, LAT + D),
          (LNG - 3 * D, LAT - D)]                            # self-intersecting: must be repaired


def to_ward(r: dict) -> dict | None:
    return {"external_id": r["code"], "number": r["code"], "name": r["name"], "names": {"kn": "ವಾರ್ಡ್"},
            "body": "Test City Corporation", "body_code": "TCC", "zone": None, "district": "Bengaluru Urban",
            "district_code": "572", "state": "Karnataka" if r["state"] == "29" else "Tamil Nadu",
            "state_code": r["state"], "lgd_code": None}


def make_dataset(tmp_path: Path, rows: list[tuple[str, str, str, list]], version: str = "v1") -> tuple:
    table = pa.table({
        "code": [r[0] for r in rows], "name": [r[1] for r in rows], "state": [r[2] for r in rows],
        "geom": pa.array([wkb_polygon(r[3]) for r in rows], type=pa.binary()),
    })
    path = tmp_path / f"wards_{version}.parquet"
    pq.write_table(table, path)
    ds = boundaries.Dataset(
        key="test_wards", title="Test wards", url="https://example.invalid/wards.parquet", file=path.name,
        sha256=boundaries.sha256_of(path), version=version, licence="CC0-1.0", attribution="test",
        source_url="https://example.invalid", priority=10, geometry_column="geom",
        columns=("code", "name", "state"), state_column="state", to_ward=to_ward)
    return ds, path


async def load(ds, path, states=frozenset({"29"})):
    async with db.session_factory() as session:
        return await boundaries.load(session, ds, path, set(states) if states else None)


V1 = [("1", "Kengeri", "29", WARD_A), ("1", "Kengeri sliver", "29", square(LNG, LAT, LNG + 0.001, LAT + 0.001)),
      ("2", "Ullal", "29", WARD_B), ("3", "Bowtie", "29", BOWTIE), ("4", "Elsewhere", "33", WARD_B)]


async def test_load_repairs_dedupes_filters_and_is_idempotent(tmp_path):
    ds, path = make_dataset(tmp_path, V1)
    report = await load(ds, path)
    assert report["status"] == "loaded"
    assert report["wards"] == 3                      # 1, 2, 3
    assert report["duplicates_dropped"] == 1         # the smaller "1" lost to the larger one
    assert report["invalid_repaired"] == 1           # the bow-tie was made valid, not dropped
    assert report["other_state"] == 1                # Tamil Nadu row filtered by --states 29
    assert (await load(ds, path))["status"] == "already loaded"


async def test_load_refuses_a_file_that_does_not_match_its_pin(tmp_path):
    ds, path = make_dataset(tmp_path, V1)
    with pytest.raises(RuntimeError, match="checksum"):
        await load(replace(ds, sha256="0" * 64), path)


async def test_complaints_are_routed_to_the_ward_containing_them(citizen, client, tmp_path):
    ds, path = make_dataset(tmp_path, V1)
    await load(ds, path)
    inside = (await citizen("kavya").report()).json()["issue"]
    assert inside["ward"]["number"] == "1" and inside["ward"]["body"] == "Test City Corporation"
    assert inside["address"].startswith("Ward 1 Kengeri")
    outside = (await citizen("ravi").report(lat=LAT + 5 * D)).json()["issue"]
    assert outside["ward"] is None   # outside every loaded ward: falls back to the nearest locality
    assert outside["area"] is not None

    at = (await client.get("/api/issues/wards/at", params={"lat": LAT, "lng": LNG + 2 * D})).json()
    assert at["number"] == "2"
    mine = (await client.get("/api/issues", params={"ward_id": inside["ward"]["id"]})).json()
    assert [i["id"] for i in mine["items"]] == [inside["id"]]


async def test_existing_issues_get_wards_when_boundaries_arrive(citizen, tmp_path):
    before = (await citizen("kavya").report()).json()["issue"]
    assert before["ward"] is None
    ds, path = make_dataset(tmp_path, V1)
    assert (await load(ds, path))["issues_assigned"] == 1


async def test_redrawn_wards_move_open_issues_but_resolved_ones_keep_their_history(citizen, client, tmp_path):
    ds1, p1 = make_dataset(tmp_path, V1, "v1")
    await load(ds1, p1)
    kavya = citizen("kavya")
    open_issue = (await kavya.report(category="garbage")).json()["issue"]
    fixed = (await kavya.report()).json()["issue"]
    await kavya.vote(fixed["id"], "resolved")
    old_ward = fixed["ward"]["id"]

    v2 = [("1", "Kengeri (2026)", "29", WARD_A), ("2", "Ullal", "29", WARD_B)]
    ds2, p2 = make_dataset(tmp_path, v2, "v2")
    report = await load(ds2, p2)
    assert report["retired_versions"] and report["issues_assigned"] == 1

    now_open = (await client.get(f"/api/issues/{open_issue['id']}")).json()
    assert now_open["ward"]["name"] == "Kengeri (2026)"
    still_fixed = (await client.get(f"/api/issues/{fixed['id']}")).json()
    assert still_fixed["ward"]["id"] == old_ward and still_fixed["ward"]["name"] == "Kengeri"

    detail = (await client.get(f"/api/issues/wards/{old_ward}")).json()
    assert detail["current"] is False and detail["resolved"] == 1


async def test_ward_map_layer_and_public_ward_stats(citizen, client, tmp_path):
    ds, path = make_dataset(tmp_path, V1)
    await load(ds, path)
    issue = (await citizen("kavya").report()).json()["issue"]
    view = {"min_lat": LAT - 0.05, "min_lng": LNG - 0.05, "max_lat": LAT + 0.05, "max_lng": LNG + 0.05}

    fc = (await client.get("/api/issues/wards", params={**view, "zoom": 14})).json()
    by_number = {f["properties"]["number"]: f for f in fc["features"]}
    assert set(by_number) == {"1", "2", "3"}
    assert by_number["1"]["properties"]["open_issues"] == 1
    assert by_number["1"]["geometry"]["type"] in {"Polygon", "MultiPolygon"}
    assert (await client.get("/api/issues/wards", params={**view, "zoom": 6})).json()["features"] == []

    stats = (await client.get(f"/api/issues/wards/{issue['ward']['id']}")).json()
    assert stats["open"] == 1 and stats["open_high_severity"] == 1 and stats["resolved"] == 0
    assert "CC0-1.0" in stats["boundary_source"]
    sources = (await client.get("/api/issues/boundaries")).json()
    assert sources[0]["key"] == "test_wards" and sources[0]["wards"] == 3
