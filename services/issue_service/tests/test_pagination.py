"""Cursor pagination: complaint feed, history and the viewport map."""
from sqlalchemy import text

from app import main
from app.main import db

from .conftest import KENGERI


async def make_issues(citizen, n: int, *, step: float = 0.01) -> list[dict]:
    """n separate complaints (far enough apart not to be merged as duplicates)."""
    out = []
    for i in range(n):
        r = await citizen(f"c{i}").report(lat=KENGERI[0] + i * step)
        assert r.status_code == 201, r.text
        out.append(r.json()["issue"])
    return out


async def all_pages(client, limit: int, **params) -> list[list[str]]:
    pages, cursor = [], None
    while True:
        q = {"limit": limit, **params, **({"cursor": cursor} if cursor else {})}
        body = (await client.get("/api/issues", params=q)).json()
        pages.append([i["id"] for i in body["items"]])
        cursor = body["next_cursor"]
        if cursor is None:
            return pages


async def test_feed_pages_cover_every_issue_once_even_with_identical_timestamps(citizen, client):
    issues = await make_issues(citizen, 7)
    async with db.engine.begin() as conn:  # worst case for OFFSET paging: every sort key ties
        await conn.execute(text("UPDATE issues SET last_reported_at = '2026-12-01T10:00:00Z'"))
    pages = await all_pages(client, 3)
    assert [len(p) for p in pages] == [3, 3, 1]
    seen = [i for p in pages for i in p]
    assert sorted(seen) == sorted(i["id"] for i in issues)
    assert seen == sorted(seen, reverse=True)  # ties broken by id, descending


async def test_new_reports_do_not_shift_later_pages(citizen, client):
    await make_issues(citizen, 4)
    first = (await client.get("/api/issues", params={"limit": 2})).json()
    await citizen("late").report(lat=KENGERI[0] - 0.5)  # newest: would push OFFSET pages down by one
    rest = (await client.get("/api/issues", params={"limit": 10, "cursor": first["next_cursor"]})).json()
    ids = [i["id"] for i in first["items"]] + [i["id"] for i in rest["items"]]
    assert len(ids) == len(set(ids)) == 4


async def test_sort_by_reporters_paginates_with_its_own_cursor(citizen, client):
    issues = await make_issues(citizen, 5)
    await citizen("extra").report(lat=issues[2]["lat"], lng=issues[2]["lng"])  # joins: 2 reporters
    pages = await all_pages(client, 2, sort="reporters")
    flat = [i for p in pages for i in p]
    assert flat[0] == issues[2]["id"] and len(flat) == len(set(flat)) == 5
    recent = (await client.get("/api/issues", params={"limit": 2})).json()["next_cursor"]
    bad = await client.get("/api/issues", params={"sort": "reporters", "cursor": recent})
    assert bad.status_code == 400  # a cursor only works with the sort that made it


async def test_garbage_cursor_is_a_400(client):
    for cursor in ("not-a-cursor", "eyJ2IjoxfQ", "e30"):
        assert (await client.get("/api/issues", params={"cursor": cursor})).status_code == 400


async def test_total_only_on_request(citizen, client):
    await make_issues(citizen, 3)
    plain = (await client.get("/api/issues", params={"limit": 1})).json()
    counted = (await client.get("/api/issues", params={"limit": 1, "include_total": "true"})).json()
    assert plain["total"] is None and counted["total"] == 3


async def test_limit_is_capped(client):
    assert (await client.get("/api/issues", params={"limit": 101})).status_code == 422


async def test_ids_filter_answers_which_of_these_are_mine(citizen, client):
    kavya = citizen("kavya")
    mine = (await kavya.report()).json()["issue"]
    other = (await citizen("ravi").report(lat=KENGERI[0] + 0.2)).json()["issue"]
    body = (await client.get("/api/issues", params={"mine": "true", "ids": f"{mine['id']},{other['id']}"},
                             headers=kavya.headers)).json()
    assert [i["id"] for i in body["items"]] == [mine["id"]]
    assert (await client.get("/api/issues", params={"ids": "nope"})).status_code == 422


async def test_issue_history_embeds_newest_page_and_pages_the_rest(citizen, client):
    issue = (await citizen("first").report()).json()["issue"]
    async with db.engine.begin() as conn:  # a long history: 45 more events
        await conn.execute(text("""
            INSERT INTO issue_events (issue_id, type, user_nick, created_at)
            SELECT :id, 'voted_unresolved', 'v' || g, now() + g * interval '1 second'
            FROM generate_series(1, 45) g"""), {"id": issue["id"]})
    detail = (await client.get(f"/api/issues/{issue['id']}")).json()
    assert detail["timeline_total"] == 46 and len(detail["timeline"]) == 20
    assert detail["timeline"][-1]["user_nick"] == "v45"  # newest last, in time order
    seen = [e["user_nick"] for e in detail["timeline"]]
    cursor = detail["timeline_next_cursor"]
    while cursor:
        page = (await client.get(f"/api/issues/{issue['id']}/events", params={"cursor": cursor, "limit": 10})).json()
        seen = [e["user_nick"] for e in reversed(page["items"])] + seen
        cursor = page["next_cursor"]
    assert len(seen) == 46 and seen[0] == "first" and seen[-1] == "v45"


async def test_map_sends_pins_zoomed_in_and_counts_zoomed_out(citizen, client, monkeypatch):
    await make_issues(citizen, 6, step=0.05)
    view = {"min_lat": 12.0, "max_lat": 13.5, "min_lng": 77.0, "max_lng": 78.0}
    near = (await client.get("/api/issues/map", params={**view, "zoom": 15})).json()
    assert near["kind"] == "issues" and near["in_view"] == 6 and len(near["items"]) == 6
    monkeypatch.setattr(main, "MAP_PIN_LIMIT", 2)
    far = (await client.get("/api/issues/map", params={**view, "zoom": 6})).json()
    assert far["kind"] == "clusters" and sum(c["issues"] for c in far["items"]) == 6
    outside = (await client.get("/api/issues/map", params={"min_lat": 20, "max_lat": 21, "min_lng": 70,
                                                            "max_lng": 71, "zoom": 15})).json()
    assert outside["in_view"] == 0 and outside["items"] == []
