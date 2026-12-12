async def test_update_language_and_name(register, client):
    auth = await register()
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    r = await client.patch("/api/users/me", headers=headers, json={"preferred_language": "hi", "real_name": "Ravi K"})
    assert r.status_code == 200
    assert r.json()["preferred_language"] == "hi"
    assert r.json()["real_name"] == "Ravi K"


async def test_unknown_language_is_rejected(register, client):
    auth = await register()
    r = await client.patch("/api/users/me", headers={"Authorization": f"Bearer {auth['access_token']}"},
                           json={"preferred_language": "xx"})
    assert r.status_code == 422


async def test_public_views_never_expose_private_fields(register, client):
    await register()
    for path in ("/api/users/leaderboard", "/api/users/profile/ravi_rides"):
        body = (await client.get(path)).text
        assert "9876543210" not in body
        assert "Ravi Kumar" not in body


async def test_reputation_ledger_updates_running_total_and_never_goes_negative(register, client):
    auth = await register()
    uid = auth["user"]["id"]
    r = await client.post(f"/internal/users/{uid}/reputation", json={"delta": 10, "reason": "new_issue"})
    assert r.status_code == 204
    await client.post(f"/internal/users/{uid}/reputation", json={"delta": -50, "reason": "withdrawn"})
    board = (await client.get("/api/users/leaderboard")).json()
    assert board[0]["reputation"] == 0


async def test_health_and_readiness(client):
    assert (await client.get("/health")).json()["status"] == "ok"
    ready = await client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok"}
    assert ready.headers["x-request-id"]
