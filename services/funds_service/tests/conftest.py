"""Integration tests against a real, freshly migrated Postgres database (see testing/database.py)."""
import os
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from testing.database import create_database, drop_database, truncate_all

DATABASE_URL = create_database("funds")
os.environ["DATABASE_URL"] = DATABASE_URL
os.environ["FUNDS_PROVIDER"] = "demo"

from aasha_common.auth import create_access_token  # noqa: E402
from aasha_common.migrations import upgrade  # noqa: E402

upgrade(Path(__file__).resolve().parent.parent, DATABASE_URL, version_table="alembic_version_funds",
        marker_table="donations")

from app.main import app, db  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    drop_database(DATABASE_URL)


@pytest.fixture(autouse=True)
async def clean_db():
    await truncate_all(db.engine, ["webhook_events", "spending_entries", "donations"])
    yield
    await db.engine.dispose()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def admin():
    return {"Authorization": f"Bearer {create_access_token(uuid.uuid4(), 'admin_kavya', role='admin')}"}


@pytest.fixture
def citizen():
    return {"Authorization": f"Bearer {create_access_token(uuid.uuid4(), 'ravi_rides')}"}
