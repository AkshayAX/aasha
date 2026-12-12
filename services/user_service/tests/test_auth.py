async def test_register_then_verify_issues_a_token(register, client):
    auth = await register()
    assert auth["token_type"] == "bearer"
    assert auth["user"]["phone"] == "+919876543210"
    assert auth["user"]["preferred_language"] == "kn"

    me = await client.get("/api/users/me", headers={"Authorization": f"Bearer {auth['access_token']}"})
    assert me.status_code == 200
    assert me.json()["nickname"] == "ravi_rides"


async def test_phone_formats_are_normalised(register, client):
    await register(phone="+91 98765-43210")
    r = await client.post("/api/users/auth/login", json={"phone": "09876543210"})
    assert r.status_code == 200


async def test_invalid_phone_is_rejected(client):
    r = await client.post("/api/users/auth/login", json={"phone": "12345"})
    assert r.status_code == 422


async def test_duplicate_phone_and_nickname_are_rejected(register, client):
    await register()
    same_phone = await client.post("/api/users/auth/register", json={
        "phone": "9876543210", "nickname": "other_nick", "real_name": "Someone"})
    assert same_phone.status_code == 409
    same_nick = await client.post("/api/users/auth/register", json={
        "phone": "9876543211", "nickname": "RAVI_RIDES", "real_name": "Someone"})
    assert same_nick.status_code == 409  # nicknames are unique case-insensitively


async def test_login_requires_registration(client):
    r = await client.post("/api/users/auth/login", json={"phone": "9876543299"})
    assert r.status_code == 404


async def test_wrong_otp_is_counted_and_locks_out(register, client):
    await register()
    await client.post("/api/users/auth/login", json={"phone": "9876543210"})
    for _ in range(2):
        r = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "000000"})
        assert r.status_code == 400
    r = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "000000"})
    assert r.status_code == 429  # third wrong code burns the challenge
    r = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
    assert r.status_code == 400  # even the right code is refused now: a new one must be requested


async def test_otp_is_single_use(register, client):
    await register()
    r = await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})
    assert r.status_code == 400


async def test_me_requires_a_valid_token(client):
    assert (await client.get("/api/users/me")).status_code == 401
    bad = await client.get("/api/users/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401


async def test_role_is_citizen_by_default_and_admin_is_carried_in_the_token(register, client):
    from sqlalchemy import update

    from aasha_common.auth import decode_token
    from app.main import db
    from app.models import User

    auth = await register()
    assert auth["user"]["role"] == "citizen" and decode_token(auth["access_token"]).role == "citizen"
    async with db.session_factory() as s:  # what `python -m app.cli grant-admin PHONE` does
        await s.execute(update(User).where(User.phone == "+919876543210").values(role="admin"))
        await s.commit()
    await client.post("/api/users/auth/login", json={"phone": "9876543210"})
    again = (await client.post("/api/users/auth/verify", json={"phone": "9876543210", "code": "123456"})).json()
    assert again["user"]["role"] == "admin" and decode_token(again["access_token"]).is_admin
