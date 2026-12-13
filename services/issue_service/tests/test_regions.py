"""Public region pages: every complaint rolls up ward -> city -> district -> state -> India."""
from app import regions
from app.main import db

from .conftest import KENGERI
from .test_directory import load_gba, load_town, sync
from .test_wards import LAT, LNG


async def page(client, code):
    r = await client.get(f"/api/issues/regions/{code}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_complaint_rolls_up_through_every_level(citizen, client, tmp_path):
    await load_gba(tmp_path)
    await sync()
    kavya, ravi = citizen("kavya"), citizen("ravi")
    pothole = (await kavya.report(lat=LAT, lng=LNG)).json()["issue"]
    await kavya.report(category="garbage", lat=LAT, lng=LNG)
    await kavya.vote(pothole["id"], "resolved")
    await ravi.report(lat=LAT, lng=LNG)                      # same pothole: still one issue
    await ravi.vote(pothole["id"], "resolved")

    detail = (await client.get(f"/api/issues/{pothole['id']}")).json()
    trail = [(r["level"], r["name"]) for r in detail["regions"]]
    assert trail == [("state", "Karnataka"), ("district", "Bengaluru Urban"),
                     ("authority", "Greater Bengaluru Authority"),
                     ("city", "Bengaluru West City Corporation"), ("ward", "Ward 21 · Kengeri")]
    ward_code = detail["regions"][-1]["code"]

    for code in (ward_code, "GBA-5", "GBA", "DIST-29-bengaluruurban", "IN-29", "IN"):
        p = await page(client, code)
        assert (p["totals"]["issues"], p["totals"]["open"], p["totals"]["resolved"]) == (2, 1, 1), code
        assert p["totals"]["resolution_rate"] == 50
    ward = await page(client, ward_code)
    assert [c["name"] for c in ward["breadcrumbs"]][-1] == "Bengaluru West City Corporation"
    assert ward["oldest_open"][0]["category_id"] == "garbage" and len(ward["months"]) == 12
    assert {c["id"]: (c["open"], c["resolved"]) for c in ward["by_category"]} == {
        "road_damage": (0, 1), "garbage": (1, 0)}
    assert ward["months"][-1] == {"month": ward["months"][-1]["month"], "reported": 2, "resolved": 1}

    india = await page(client, "IN")
    states = india["children"]["states"]
    assert [(s["code"], s["name"], s["open"]) for s in states["items"]] == [("IN-29", "Karnataka", 1)]
    assert states["total"] == 1 and states["next_cursor"] is None
    state = await page(client, "IN-29")
    assert [d["name"] for d in state["children"]["districts"]["items"]] == ["Bengaluru Urban"]
    assert [c["code"] for c in state["children"]["cities"]["items"]] == ["GBA-5"]
    city = await page(client, "GBA-5")
    assert [w["code"] for w in city["children"]["wards"]["items"]] == [ward_code]
    assert city["office"]["name"] == "Bengaluru West City Corporation"


async def test_towns_elsewhere_and_rural_places_have_pages(citizen, client, tmp_path):
    await load_town(tmp_path, "Pune (M Corp.)", "802814", "Maharashtra", "27", "Pune")
    await sync()
    await citizen("asha").report(lat=LAT, lng=LNG)
    async with db.session_factory() as session:
        bihar = (await session.execute(regions.text("SELECT lat, lng, district FROM areas WHERE state = 'Bihar' LIMIT 1"
                                                    ))).first()
    rural = (await citizen("ravi").report(lat=bihar.lat, lng=bihar.lng)).json()["issue"]

    assert (await page(client, "ULB-802814"))["totals"]["open"] == 1
    assert (await page(client, "IN-27"))["children"]["cities"]["items"][0]["name"] == "Pune Municipal Corporation"
    detail = (await client.get(f"/api/issues/{rural['id']}")).json()
    assert [r["level"] for r in detail["regions"]] == ["state", "district"]
    assert detail["regions"][1]["name"] == bihar.district
    district = await page(client, detail["regions"][1]["code"])
    assert district["totals"]["open"] == 1 and district["children"]["cities"]["items"] == []


async def test_regions_are_recomputed_when_wards_arrive(citizen, client, tmp_path):
    issue = (await citizen("kavya").report(lat=LAT, lng=LNG)).json()["issue"]
    before = (await client.get(f"/api/issues/{issue['id']}")).json()["regions"]
    assert all(r["level"] != "ward" for r in before)
    await load_gba(tmp_path)          # boundaries load assigns wards, then regions
    await sync()
    async with db.session_factory() as session:
        await regions.refresh(session)    # body codes resolve once the directory knows GBA-5
        await session.commit()
    after = (await client.get(f"/api/issues/{issue['id']}")).json()["regions"]
    assert [r["level"] for r in after][-2:] == ["city", "ward"]


async def test_search_and_unknown_codes(citizen, client, tmp_path):
    await load_gba(tmp_path)
    await sync()
    await citizen("kavya").report(lat=KENGERI[0], lng=KENGERI[1])
    found = (await client.get("/api/issues/regions/search?q=bengaluru")).json()
    assert {"GBA", "GBA-5", "DIST-29-bengaluruurban"} <= {f["code"] for f in found}
    assert (await client.get("/api/issues/regions/search?q=karna")).json()[0]["code"] == "IN-29"
    for code in ("IN-99", "W-999999", "NOPE", "ULB-0"):
        assert (await client.get(f"/api/issues/regions/{code}")).status_code == 404


async def test_child_lists_page_through_every_region(citizen, client):
    async with db.session_factory() as session:
        spots = (await session.execute(regions.text(
            "SELECT DISTINCT ON (state) state, lat, lng FROM areas ORDER BY state, id LIMIT 4"))).all()
    for i, spot in enumerate(spots):
        for n in range(i + 1):  # different open counts, so the ranking is deterministic
            assert (await citizen(f"s{i}{n}").report(lat=spot.lat + n * 0.01, lng=spot.lng)).status_code == 201
    first = (await page(client, "IN"))["children"]["states"]
    assert first["total"] == len(spots)
    seen = [s["code"] for s in first["items"]]
    cursor = first["next_cursor"]
    while cursor:  # (the region page embeds 50; page the rest 1 at a time to exercise the cursor)
        more = (await client.get("/api/issues/regions/IN/children/states", params={"cursor": cursor})).json()
        seen += [s["code"] for s in more["items"]]
        cursor = more["next_cursor"]
    one = (await client.get("/api/issues/regions/IN/children/states", params={"limit": 1})).json()
    two = (await client.get("/api/issues/regions/IN/children/states",
                            params={"limit": 1, "cursor": one["next_cursor"]})).json()
    assert one["items"][0]["open"] >= two["items"][0]["open"] and one["items"] != two["items"]
    assert len(seen) == len(set(seen)) == len(spots)
    assert (await client.get("/api/issues/regions/IN/children/wards")).status_code == 404


async def test_region_reads_are_publicly_cacheable(citizen, client):
    """Region data is identical for every viewer, so the gateway / a CDN may cache it (a shared ward link
    must not turn into one database query per visitor)."""
    assert (await citizen("cache").report()).status_code == 201
    for url in ("/api/issues/regions/IN", "/api/issues/regions/IN/children/states",
                "/api/issues/regions/search?q=karn"):
        r = await client.get(url)
        assert r.status_code == 200, url
        assert r.headers["cache-control"].startswith("public, max-age=60"), url
