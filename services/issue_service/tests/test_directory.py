"""Responsible-office directory: generated structure, placeholders, admin uploads, routing and escalation."""
import uuid
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from aasha_common.auth import create_access_token
from app import directory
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
    return await load(replace(ds, key=directory.WARD_DATASET, to_ward=gba_like), path)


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
    # 1 corporation + 1 zone + 3 ward offices + the BWSSB agency office
    assert report["offices"] == 6 and report["wards_covered"] == 3
    assert report["positions"] == 7 + 7 + 3 * 3 + 1
    assert (await sync())["offices"] == 6   # idempotent


async def test_demo_mode_fills_every_post_with_a_stable_fictional_holder(tmp_path):
    await load_gba(tmp_path)
    assert (await sync(include_demo=True, demo_email=DEMO_EMAIL))["placeholders"] == 24
    assert (await sync(include_demo=True, demo_email=DEMO_EMAIL))["placeholders"] == 0   # stable, not reshuffled
    async with db.session_factory() as session:
        post = await session.scalar(directory.select(directory.Position).where(
            directory.Position.code == "GBA-5/W/21/ae_works"))
        assert post.holder_name == directory.placeholder_name(post.code)
        assert post.email == DEMO_EMAIL and post.contact_status == "demo"
    # a different demo inbox later: placeholders follow it
    assert (await sync(include_demo=True, demo_email="other@example.org"))["placeholders"] == 24


async def test_unverified_posts_are_never_recipients(tmp_path, citizen, client):
    await load_gba(tmp_path)
    await sync()
    issue = (await citizen("kavya").report(category="garbage")).json()["issue"]
    r = (await client.get(f"/api/issues/{issue['id']}/responsible")).json()
    assert r["status"] == "needs_contact" and r["department"] == "swm"
    assert [s["title"] for s in r["chain"]] == [
        "Junior Health Inspector (Solid Waste)", "Ward Officer", "Zonal Health Officer",
        "Joint Commissioner (Zone)", "Chief Health Officer", "Commissioner"]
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
    assert [s["title"] for s in r["chain"]] == ["Grievance Cell"]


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
    west = next(a for a in (await client.get("/api/issues/directory/coverage")).json()["agencies"]
                if a["code"] == "GBA-5")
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


async def test_digest_goes_to_verified_posts_and_holds_the_rest(tmp_path, citizen, client):
    await load_gba(tmp_path)
    await sync()
    await upload(csv_of(verified("GBA-5/W/21/ae_works", "Eng", "ae.w21@example.gov.in")))
    kavya = citizen("kavya")
    await kavya.report(category="road_damage")      # -> verified ward engineer
    await kavya.report(category="garbage")          # -> nobody verified: held
    digest = (await client.get("/api/issues/digests/preview")).json()
    assert [m["to"] for m in digest["mails"]] == ["ae.w21@example.gov.in"]
    assert digest["mails"][0]["issues"][0]["ward"] == "21 Kengeri"
    assert digest["held_for_review"] == {"needs_contact": 1}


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

    export = await client.get("/api/issues/admin/directory/files/contacts/export.csv", headers=admin)
    assert export.headers["content-type"].startswith("text/csv")
    lines = export.text.splitlines()
    assert lines[0].startswith("position_code,office,title") and len(lines) == 1 + 24

    # edit one line of the export and re-upload it (extra columns are ignored)
    row = "GBA-5/W/21/ae_works,Ward 21 Kengeri office,Assistant Engineer (Works),roads,"
    edited = export.text.replace(row + ",,,unverified", row + "R. Real,ae.w21@example.gov.in,,verified,"
                                 "https://example.gov.in/x,2026-12-01,admin:kavya")
    files_ = {"file": ("contacts.csv", edited.encode(), "text/csv")}
    preview = (await client.post("/api/issues/admin/directory/files/contacts/upload", files=files_,
                                 headers=admin)).json()
    assert preview["dry_run"] is True and preview["summary"]["updated"] == 1 and preview["errors"] == []
    applied = (await client.post("/api/issues/admin/directory/files/contacts/upload?dry_run=false",
                                 files=files_, headers=admin)).json()
    assert applied["applied"] is True

    history = (await client.get("/api/issues/admin/directory/imports", headers=admin)).json()
    assert history[0]["kind"] == "contacts" and history[0]["actor"] == "admin_kavya" and history[0]["has_file"]
    original = await client.get(f"/api/issues/admin/directory/imports/{history[0]['id']}/file", headers=admin)
    assert "R. Real" in original.text

    bad = await client.post("/api/issues/admin/directory/files/contacts/upload?dry_run=false",
                            files={"file": ("c.csv", b"nonsense\n1\n", "text/csv")}, headers=admin)
    assert bad.status_code == 422
