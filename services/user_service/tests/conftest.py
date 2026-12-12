"""Integration tests against a real, freshly migrated Postgres database (see testing/database.py)."""
import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from testing.database import create_database, drop_database, truncate_all

# Must be set before the app module reads its settings.
DATABASE_URL = create_database("user")
os.environ["DATABASE_URL"] = DATABASE_URL
os.environ["OTP_PROVIDER"] = "mock"
os.environ["OTP_MOCK_CODE"] = "123456"
os.environ["OTP_RESEND_SECONDS"] = "0"   # the cooldown has its own test

from aasha_common.migrations import upgrade  # noqa: E402

upgrade(Path(__file__).resolve().parent.parent, DATABASE_URL, version_table="alembic_version_user",
        marker_table="users")

from app.main import app, db  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    drop_database(DATABASE_URL)


@pytest.fixture(autouse=True)
async def clean_db():
    await truncate_all(db.engine, ["user_badges", "points_ledger", "issue_reports", "processed_events",
                                    "reputation_events", "otp_sends", "otp_challenges", "users"])
    yield
    await db.engine.dispose()  # connections are bound to this test's event loop


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def register(client):
    async def _register(phone="9876543210", nickname="ravi_rides", real_name="Ravi Kumar", language="kn"):
        r = await client.post("/api/users/auth/register", json={
            "phone": phone, "nickname": nickname, "real_name": real_name, "preferred_language": language})
        assert r.status_code == 200, r.text
        r = await client.post("/api/users/auth/verify", json={"phone": phone, "code": "123456"})
        assert r.status_code == 200, r.text
        return r.json()
    return _register
