"""Dedup rules: one real-world problem is one issue; nearby reports of the same category join it."""
import asyncio

from sqlalchemy import text

from app.main import db

from .conftest import KENGERI, metres_north


async def test_first_report_creates_a_numbered_issue_in_the_right_area(citizen):
    r = await citizen("kavya").report()
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["merged"] is False
    assert body["issue"]["code"] == "AAS-00001"
    assert body["issue"]["reporters_count"] == 1
    assert body["issue"]["area"]["name"] == "Kengeri"


async def test_nearby_report_of_same_category_joins_the_issue(citizen):
    first = (await citizen("kavya").report()).json()
    second = (await citizen("ravi").report(lat=metres_north(KENGERI[0], 20))).json()
    assert second["merged"] is True
    assert second["issue"]["id"] == first["issue"]["id"]
    assert second["issue"]["reporters_count"] == 2


async def test_same_citizen_reporting_twice_is_not_double_counted(citizen):
    kavya = citizen("kavya")
    await kavya.report()
    again = (await kavya.report()).json()
    assert again["already_reported"] is True
    assert again["issue"]["reporters_count"] == 1


async def test_outside_radius_or_other_category_is_a_new_issue(citizen):
    first = (await citizen("kavya").report()).json()
    far = (await citizen("ravi").report(lat=metres_north(KENGERI[0], 200))).json()  # pothole radius is 30 m
    other = (await citizen("jyothi").report(category="garbage")).json()
    assert far["merged"] is False and far["issue"]["id"] != first["issue"]["id"]
    assert other["merged"] is False and other["issue"]["id"] != first["issue"]["id"]


async def test_old_issue_outside_the_time_window_is_not_joined(citizen):
    first = (await citizen("kavya").report()).json()
    async with db.engine.begin() as conn:
        await conn.execute(text("UPDATE issues SET last_reported_at = now() - interval '60 days'"))
    later = (await citizen("ravi").report()).json()
    assert later["merged"] is False
    assert later["issue"]["id"] != first["issue"]["id"]


async def test_simultaneous_reports_never_create_duplicates(citizen):
    people = [citizen(f"c{i}") for i in range(6)]
    results = await asyncio.gather(*(p.report() for p in people))
    assert all(r.status_code == 201 for r in results)
    assert len({r.json()["issue"]["id"] for r in results}) == 1
    final = max(r.json()["issue"]["reporters_count"] for r in results)
    assert final == 6


async def test_unknown_category_and_bad_coordinates_are_rejected(citizen):
    assert (await citizen().report(category="nope")).status_code == 422
    assert (await citizen().report(lat=123.0)).status_code == 422


async def test_reporting_requires_login(client):
    r = await client.post("/api/issues/reports", json={})
    assert r.status_code == 401
