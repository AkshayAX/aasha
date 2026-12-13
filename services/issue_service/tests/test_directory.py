"""Responsible-office directory: generated structure, placeholders, admin uploads, routing and escalation."""
import uuid
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from aasha_common.auth import create_access_token
from app import boundaries, directory
from app.main import db

from .conftest import KENGERI
from .test_wards import LAT, LNG, WARD_A, WARD_B, D, load, make_dataset, square

HEADER = "position_code,holder_name,email,phone,status,source_url,verified_at,verified_by,notes\n"
TODAY = date(2026, 12, 12)
DEMO_EMAIL = "inbox@example.org"


def gba_like(r: dict) -> dict:
    return {"external_id": f"5-{r['code']}", "number": r["code"], "name": r["name"], "names": {"kn": "ಕೆಂಗೇರಿ"},
            "body": "Bengaluru West City Corporation", "body_code": "GBA-5", "zone": "Rajarajeshwarinagar",
            "district": "Bengaluru Urban", "district_code": "572", "state": "Karnataka", "state_code": "29",
            "lgd_code": None}


WARDS = [("21", "Kengeri", "29", WARD_A), ("22", "Ullal", "29", WARD_B),
         ("23", "Hemmigepura", "29", square(LNG - 3 * D, LAT - D, LNG - D, LAT + D))]


async def load_gba(tmp_path: Path, rows=WARDS, version="v1"):
    ds, path = make_dataset(tmp_path, rows, version)
    return await load(replace(ds, key="gba_wards_2025", to_ward=gba_like), path)


def town_like(body: str, body_code: str, state: str, state_code: str, district: str):
    """An all-India (SBM-style) ward layer row for a city or town outside Bengaluru."""
    def to_ward(r: dict) -> dict:
        return {"external_id": f"{body_code}-{r['code']}", "number": r["code"], "name": r["name"], "names": None,
                "body": body, "body_code": body_code, "zone": None, "district": district, "district_code": None,
                "state": state, "state_code": state_code, "lgd_code": None}
    return to_ward


async def load_town(tmp_path: Path, body: str, body_code: str, state: str, state_code: str, district: str,
                    rows=WARDS):
    ds, path = make_dataset(tmp_path, rows, "v1")
    return await load(replace(ds, key="sbm_wards", to_ward=town_like(body, body_code, state, state_code, district)),
                      path, states=None)


async def offices_by_kind(prefix: str = "") -> dict[str, int]:
    async with db.session_factory() as session:
        rows = await session.execute(directory.text(
            "SELECT kind, count(*) FROM offices WHERE active AND code LIKE :p GROUP BY kind"), {"p": prefix + "%"})
        return dict(rows.all())


async def active_posts() -> int:
    async with db.session_factory() as session:
        return await session.scalar(directory.text("SELECT count(*) FROM positions WHERE active"))


async def sync(**kw):
    async with db.session_factory() as session:
        return await directory.sync(session, **kw)


def csv_of(*rows: str) -> bytes:
    return (HEADER + "".join(r + "\n" for r in rows)).encode()


def verified(code: str, holder: str, email: str, when: str = "2026-11-30") -> str:
    return f"{code},{holder},{email},,verified,https://example.gov.in/contacts,{when},admin:kavya,"


async def upload(content: bytes, *, apply: bool = True, mode: str = "update", demo: bool = False, kind="contacts"):
    async with db.session_factory() as session:
        if apply:
            return await directory.apply_upload(session, kind, content, mode=mode, actor="test", filename="c.csv",
                                                demo_email=DEMO_EMAIL, demo=demo, today=TODAY)
        return await directory.plan_upload(session, kind, content, mode=mode, demo_email=DEMO_EMAIL, today=TODAY)


@pytest.fixture
def admin(client):
    token = create_access_token(uuid.uuid4(), "admin_kavya", role="admin")
    return {"Authorization": f"Bearer {token}"}


async def test_structure_is_generated_from_the_ward_layer(tmp_path):
    await load_gba(tmp_path)
    report = await sync()
    # Bengaluru West: corporation -> zone -> 3 ward offices, plus BWSSB, the Karnataka state office, and a
    # district office for every district known from wards and seeded areas (all over India)
    assert await offices_by_kind("GBA-5") == {"corporation": 1, "zone": 1, "ward": 3}
    kinds = await offices_by_kind()
    assert kinds["agency"] == 1 and kinds["state"] == len(boundaries.LGD_STATES) and kinds["district"] >= 10
    assert report["wards_covered"] == 3 and report["states"] == kinds["state"]
    again = await sync()   # idempotent
    assert again["offices"] == report["offices"] and again["positions_deactivated"] == 0


async def test_demo_mode_fills_every_post_with_a_stable_fictional_holder(tmp_path):
    await load_gba(tmp_path)
    posts = (await sync(include_demo=True, demo_email=DEMO_EMAIL))["placeholders"]
    assert posts == await active_posts()
    assert (await sync(include_demo=True, demo_email=DEMO_EMAIL))["placeholders"] == 0   # stable, not reshuffled
    async with db.session_factory() as session:
        post = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/21/ae_works"))
        assert post.holder_name == directory.placeholder_name(post.code)
        assert post.email == DEMO_EMAIL and post.contact_status == "demo"
    # a different demo inbox later: placeholders follow it
    assert (await sync(include_demo=True, demo_email="other@example.org"))["placeholders"] == posts


async def test_unverified_posts_are_never_recipients(tmp_path, citizen, client):
    await load_gba(tmp_path)
    await sync()
    issue = (await citizen("kavya").report(category="garbage")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["status"] == "needs_contact" and r["department"] == "swm"
    assert [s["title"] for s in r["chain"]] == [
        "Junior Health Inspector (Solid Waste)", "Ward Officer", "Zonal Health Officer",
        "Joint Commissioner (Zone)", "Chief Health Officer", "Commissioner",
        "Director of Municipal Administration", "Principal Secretary (Urban Development)"]
    assert not any(s["recipient"] for s in r["chain"])


async def test_routing_escalates_to_the_first_verified_post(tmp_path, citizen, client):
    await load_gba(tmp_path)
    await sync()
    await upload(csv_of(verified("GBA-5/Z/rajarajeshwarinagar/zonal_health_officer", "Dr. Example",
                                 "zho.rrnagar@example.gov.in")))
    issue = (await citizen("kavya").report(category="garbage")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["status"] == "routed"
    to = [s for s in r["chain"] if s["recipient"]]
    assert len(to) == 1 and to[0]["title"] == "Zonal Health Officer" and to[0]["holder_name"] == "Dr. Example"
    assert "zho.rrnagar@example.gov.in" not in str(r)   # contact details are not published


async def test_real_contacts_survive_resyncs_and_placeholders(tmp_path):
    await load_gba(tmp_path)
    await sync(include_demo=True, demo_email=DEMO_EMAIL)
    await upload(csv_of(verified("GBA-5/W/21/ae_works", "R. Real", "ae.w21@example.gov.in")), demo=True)
    await sync(include_demo=True, demo_email="other@example.org")
    async with db.session_factory() as session:
        post = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/21/ae_works"))
        assert (post.holder_name, post.email, post.contact_status) == ("R. Real", "ae.w21@example.gov.in", "verified")


async def test_water_goes_to_the_utility_not_the_corporation(tmp_path, citizen, client):
    await load_gba(tmp_path)
    await sync()
    issue = (await citizen("kavya").report(category="water_supply")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["agency"] == "Bangalore Water Supply and Sewerage Board" and r["agency_helpline"] == "1916"
    assert r["chain"][0]["title"] == "Grievance Cell"   # then the state, for escalation


@pytest.mark.parametrize("row, problem", [
    ("GBA-5/W/21/ae_works,X,ae@example.gov.in,,verified,,2026-11-30,someone,", "source_url"),
    ("GBA-5/W/21/ae_works,X,ae@example.gov.in,,verified,https://x.gov.in,,someone,", "verified_at"),
    ("GBA-5/W/21/ae_works,X,ae@example.gov.in,,verified,https://x.gov.in,2027-01-01,someone,", "future"),
    (verified("GBA-5/W/21/ae_works", "X", "ae@demo.aasha.invalid"), ".invalid"),
    ("GBA-5/W/21/ae_works,X,real.person@example.gov.in,,demo,,,,", "demo contacts"),
    (verified("GBA-5/W/99/ae_works", "X", "ae@example.gov.in"), "unknown position_code"),
    ("GBA-5/W/21/ae_works,X,not-an-email,,unverified,,,,", "invalid email"),
])
async def test_a_bad_row_rejects_the_whole_upload(tmp_path, row, problem):
    await load_gba(tmp_path)
    await sync()
    result = await upload(csv_of(verified("GBA-5/W/22/ae_works", "Good Row", "ae.w22@example.gov.in"), row))
    assert any(problem in e for e in result["errors"]), result["errors"]
    assert result["errors"][0].startswith("line 3")           # points at the spreadsheet line
    async with db.session_factory() as session:               # the good row was not applied either
        kept = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/22/ae_works"))
        assert kept.contact_status == "unverified"


async def test_upload_file_checks(tmp_path):
    await load_gba(tmp_path)
    await sync()
    missing = await upload(b"position_code,email\nGBA-5/W/21/ae_works,a@b.in\n", apply=False)
    assert "missing required column(s): status" in missing["errors"][0]
    bom = "﻿".encode() + csv_of("GBA-5/W/21/ae_works,X,,,unverified,,,,")   # Excel's "CSV UTF-8"
    assert (await upload(bom, apply=False))["errors"] == []
    dup = csv_of("GBA-5/W/21/ae_works,X,,,unverified,,,,", "GBA-5/W/21/ae_works,Y,,,unverified,,,,")
    assert "duplicate of line 2" in (await upload(dup, apply=False))["errors"][0]


async def test_dry_run_previews_and_replace_clears_missing_posts(tmp_path):
    await load_gba(tmp_path)
    await sync()
    first = csv_of(verified("GBA-5/W/21/ae_works", "A", "a@example.gov.in"),
                   verified("GBA-5/W/22/ae_works", "B", "b@example.gov.in"))
    plan = await upload(first, apply=False)
    assert plan["summary"]["updated"] == 2 and plan["changes"][0]["fields"]["holder_name"] == [None, "A"]
    assert (await upload(first))["applied"] is True
    assert (await upload(first, apply=False))["summary"] == {"unchanged": 2, "status_verified": 2, "cleared": 0}
    only_a = csv_of(verified("GBA-5/W/21/ae_works", "A", "a@example.gov.in"))
    assert (await upload(only_a, mode="replace"))["summary"]["cleared"] == 1


async def test_old_verifications_are_flagged_stale_in_coverage(tmp_path, client, admin):
    await load_gba(tmp_path)
    await sync()
    old = (date.today() - timedelta(days=400)).isoformat()
    async with db.session_factory() as session:
        content = csv_of(verified("GBA-5/W/21/ae_works", "X", "x@example.gov.in", old))
        await directory.apply_upload(session, "contacts", content, actor="t", filename="c.csv")
    west = next(a for a in (await client.get("/api/issues/directory/coverage")).json()["regions"]
                if a["code"] == "29")
    assert west["verified"] == 1 and west["oldest_verification"] == old


async def test_redrawn_wards_deactivate_their_offices(tmp_path):
    await load_gba(tmp_path)
    await sync()
    await load_gba(tmp_path, WARDS[:2], "v2")      # ward 23 no longer exists
    report = await sync()
    assert report["offices_deactivated"] == 1 and report["positions_deactivated"] == 3


async def test_complaints_outside_mapped_wards_say_so(citizen, client):
    issue = (await citizen("kavya").report(lat=KENGERI[0] + 1)).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["status"] == "no_ward" and r["chain"] == []


# ---------------------------------------------------------------- beyond Bengaluru
async def test_a_municipal_corporation_elsewhere_gets_ward_offices_and_national_routing(tmp_path, citizen, client):
    await load_town(tmp_path, "Pune (M Corp.)", "802814", "Maharashtra", "27", "Pune")
    await sync()
    assert await offices_by_kind("ULB-802814") == {"corporation": 1, "ward": 3}
    issue = (await citizen("kavya").report(category="garbage")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["agency"] == "Pune Municipal Corporation" and r["department"] == "swm"
    assert [s["title"] for s in r["chain"]] == [
        "Junior Health Inspector (Solid Waste)", "Ward Officer", "Chief Health Officer", "Commissioner",
        "Director of Municipal Administration", "Principal Secretary (Urban Development)"]
    assert r["chain"][-1]["office"] == "Urban Development Department, Maharashtra"
    water = (await citizen("kavya").report(category="water_supply")).json()["issue"]   # no BWSSB outside Bengaluru
    wr = (await client.get(f"/api/issues/{water['id']}/responsible")).json()
    assert wr["agency"] == "Pune Municipal Corporation"
    assert [s["title"] for s in wr["chain"]][:2] == ["Ward Officer", "Chief Engineer (Water Supply)"]


async def test_a_small_town_is_one_office_for_all_its_wards(tmp_path, citizen, client):
    await load_town(tmp_path, "Saswad (Cmc)", "802999", "Maharashtra", "27", "Pune")
    await sync()
    assert await offices_by_kind("ULB-802999") == {"municipality": 1}
    issue = (await citizen("kavya").report(category="road_damage")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["agency"] == "Saswad City Municipal Council"
    assert [s["title"] for s in r["chain"]][:2] == ["Municipal Engineer", "Commissioner / Chief Officer"]


async def test_state_overrides_beat_national_defaults(tmp_path, citizen, client):
    await load_town(tmp_path, "Saswad (Cmc)", "802999", "Maharashtra", "27", "Pune")
    await sync()
    await upload(b"scope,category_id,department,agency_code,note\nIN-27,fallen_tree,general,,State rule\n",
                 kind="routing")
    issue = (await citizen("kavya").report(category="fallen_tree")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["department"] == "general" and r["note"] == "State rule"


async def test_rural_complaints_go_to_the_district_office(citizen, client):
    """No ward layer covers the place: the district office of the nearest known locality is responsible."""
    async with db.session_factory() as session:
        area = (await session.execute(directory.text(
            "SELECT lat, lng, district FROM areas WHERE state = 'Bihar' LIMIT 1"))).first()
    await sync()
    issue = (await citizen("kavya").report(category="road_damage", lat=area.lat, lng=area.lng)).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["status"] == "needs_contact" and r["agency"] == f"District Administration, {area.district}"
    assert [s["title"] for s in r["chain"]] == [
        "Chief Executive Officer (Zilla Parishad)", "District Collector / Deputy Commissioner",
        "Director of Municipal Administration", "Principal Secretary (Urban Development)"]


def test_body_kinds_and_names_are_read_from_messy_source_names():
    assert directory.infer_body_kind("Hubli-Dharwad", 67) == "corporation"          # by size
    assert directory.infer_body_kind("Kalbruagi Mcorp", 1) == "corporation"
    assert directory.infer_body_kind("Anekal (Tmc)", 27) == "municipality"
    assert directory._tidy_body_name("Hosapete (Cmc)") == "Hosapete City Municipal Council"
    assert directory._tidy_body_name("Kalbruagi Mcorp") == "Kalbruagi Municipal Corporation"
    assert directory._tidy_body_name("Koratagere (Tp)") == "Koratagere Town Panchayat"
    assert directory._tidy_body_name("Tumakuru") == "Tumakuru"
    assert directory.infer_body_kind("Indore (Imc)", 20) == "corporation"
    assert directory._tidy_body_name("Indore (Imc)") == "Indore Municipal Corporation"
    assert directory.infer_body_kind("Dandeli (Cmc)", 30) == "municipality"
    assert directory._ward_office_name("58", "Ward 58") == "Ward 58 office"
    assert directory._ward_office_name("21", "Kengeri") == "Ward 21 Kengeri office"
    assert directory.state_code_for("NCT of Delhi") == "7" and directory.state_code_for("TAMIL NADU") == "33"


# ---------------------------------------------------------------- admin API
async def test_admin_endpoints_need_the_admin_role(client, citizen):
    assert (await client.get("/api/issues/admin/directory/files")).status_code == 401
    r = await client.get("/api/issues/admin/directory/files", headers=citizen("not_admin").headers)
    assert r.status_code == 403


async def test_admin_sees_formats_exports_uploads_and_history(tmp_path, client, admin):
    await load_gba(tmp_path)
    await sync()
    files = (await client.get("/api/issues/admin/directory/files", headers=admin)).json()
    contacts = next(f for f in files if f["kind"] == "contacts")
    status_field = next(f for f in contacts["fields"] if f["name"] == "status")
    assert status_field["required"] and status_field["allowed"] == ["verified", "unverified", "demo"]
    assert contacts["template"].startswith("position_code,holder_name,email")

    export = await client.get("/api/issues/admin/directory/files/contacts/export.csv?state=29", headers=admin)
    assert export.headers["content-type"].startswith("text/csv")
    lines = export.text.splitlines()
    assert lines[0].startswith("position_code,office,title")
    assert any(line.startswith("GBA-5/W/21/ae_works,") for line in lines)
    assert not any(line.startswith(("IN-27", "DIST-27")) for line in lines)   # one state per file

    # edit one line of the export and re-upload it (extra columns are ignored)
    row = "GBA-5/W/21/ae_works,Ward 21 Kengeri office,Assistant Engineer (Works),roads,"
    edited = export.text.replace(row + ",,,unverified", row + "R. Real,ae.w21@example.gov.in,,verified,"
                                 "https://example.gov.in/x,2026-12-01,admin:kavya")
    files_ = {"file": ("contacts.csv", edited.encode(), "text/csv")}
    preview = (await client.post("/api/issues/admin/directory/files/contacts/upload", files=files_,
                                 headers=admin)).json()
    assert preview["dry_run"] is True and preview["summary"]["updated"] == 1 and preview["errors"] == []
    assert preview["changes_total"] == 1 and preview["errors_total"] == 0
    report = await client.post("/api/issues/admin/directory/files/contacts/upload?report=true", files=files_,
                               headers=admin)
    assert report.headers["content-type"].startswith("text/csv")
    assert "change,GBA-5/W/21/ae_works" in report.text and "ae.w21@example.gov.in" in report.text
    applied = (await client.post("/api/issues/admin/directory/files/contacts/upload?dry_run=false",
                                 files=files_, headers=admin)).json()
    assert applied["applied"] is True

    history = (await client.get("/api/issues/admin/directory/imports", headers=admin)).json()["items"]
    assert history[0]["kind"] == "contacts" and history[0]["actor"] == "admin_kavya" and history[0]["has_file"]
    original = await client.get(f"/api/issues/admin/directory/imports/{history[0]['id']}/file", headers=admin)
    assert "R. Real" in original.text

    bad = await client.post("/api/issues/admin/directory/files/contacts/upload?dry_run=false",
                            files={"file": ("c.csv", b"nonsense\n1\n", "text/csv")}, headers=admin)
    assert bad.status_code == 422


async def test_columns_left_out_of_an_upload_keep_their_stored_values(tmp_path):
    await load_gba(tmp_path)
    await sync()
    full = "position_code,holder_name,email,phone,status,source_url,verified_at,verified_by,notes\n" \
           "GBA-5/W/21/ae_works,R. Real,ae.w21@example.gov.in,080-22975500,verified,https://example.gov.in/x," \
           "2026-11-30,admin:kavya,Confirmed by phone\n"
    assert (await upload(full.encode()))["applied"] is True

    # a slim file: only a new email; name, phone, source and verification are kept, and it still validates
    slim = b"position_code,status,email\nGBA-5/W/21/ae_works,verified,ae.ward21@example.gov.in\n"
    plan = await upload(slim, apply=False)
    assert plan["errors"] == [] and list(plan["changes"][0]["fields"]) == ["email"]
    assert (await upload(slim))["applied"] is True
    async with db.session_factory() as session:
        post = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/21/ae_works"))
        assert (post.email, post.holder_name, post.phone, post.verified_by, post.notes) == (
            "ae.ward21@example.gov.in", "R. Real", "080-22975500", "admin:kavya", "Confirmed by phone")

    # a blank cell in a column that IS in the file clears that field
    assert (await upload(b"position_code,status,phone\nGBA-5/W/21/ae_works,verified,\n"))["applied"] is True
    async with db.session_factory() as session:
        post = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/21/ae_works"))
        assert post.phone is None and post.email == "ae.ward21@example.gov.in"

    # a slim file can't sneak past the rules: marking an unsourced post verified is still refused
    bad = await upload(b"position_code,status,email\nGBA-5/W/22/ae_works,verified,ae.w22@example.gov.in\n",
                       apply=False)
    assert any("source_url" in e for e in bad["errors"])


async def test_routing_rows_without_optional_columns_keep_the_agency(tmp_path):
    await load_gba(tmp_path)
    await sync()
    plan = await upload(b"scope,category_id,department\nGBA,water_supply,water\n", apply=False, kind="routing")
    assert plan["errors"] == [] and plan["summary"] == {"unchanged": 1}   # still routed to BWSSB


async def test_startup_sync_is_skipped_when_nothing_changed(tmp_path):
    """Restarts don't regenerate the directory; new boundaries, edited reference files or demo settings do."""
    await load_gba(tmp_path)
    assert (await sync(if_changed=True)).get("status") != "unchanged"       # first start builds it
    assert (await sync(if_changed=True))["status"] == "unchanged"           # restart: skipped
    assert (await sync(if_changed=True, include_demo=True, demo_email=DEMO_EMAIL)).get("status") != "unchanged"
    assert (await sync(if_changed=True, include_demo=True, demo_email=DEMO_EMAIL))["status"] == "unchanged"

    ref = tmp_path / "reference"
    ref.mkdir()
    for f in directory.REFERENCE_DIR.iterdir():
        (ref / f.name).write_bytes(f.read_bytes())
    same = await sync(if_changed=True, include_demo=True, demo_email=DEMO_EMAIL, reference_dir=ref)
    assert same["status"] == "unchanged"                                    # same content, other path
    with (ref / "body_overrides.csv").open("a") as fh:
        fh.write("\n")
    assert (await sync(if_changed=True, include_demo=True, demo_email=DEMO_EMAIL, reference_dir=ref)
            ).get("status") != "unchanged"                                  # edited file: rebuilt

    await load_gba(tmp_path, rows=WARDS[:2], version="v2")                  # new boundary version
    assert (await sync(if_changed=True, include_demo=True, demo_email=DEMO_EMAIL, reference_dir=ref)
            ).get("status") != "unchanged"
    assert await sync() != {"status": "unchanged"}                          # explicit sync always runs
