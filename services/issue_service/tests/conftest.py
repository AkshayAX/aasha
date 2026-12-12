"""Integration tests against a real, freshly migrated and seeded Postgres database."""
import asyncio
import os
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from testing.database import create_database, drop_database, truncate_all

DATABASE_URL = create_database("issue")
os.environ["DATABASE_URL"] = DATABASE_URL
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["USER_SERVICE_URL"] = "http://127.0.0.1:9"  # reputation push is best-effort: fails fast here
os.environ["UPLOAD_DIR"] = "/tmp/aasha-test-uploads"

from aasha_common.auth import create_access_token  # noqa: E402
from aasha_common.migrations import upgrade  # noqa: E402

upgrade(Path(__file__).resolve().parent.parent, DATABASE_URL, version_table="alembic_version_issue",
        marker_table="issues")

from app.main import app, db  # noqa: E402
from app.seed import seed_reference  # noqa: E402


async def _seed() -> None:
    async with db.session_factory() as s:
        await seed_reference(s)
    await db.engine.dispose()


asyncio.run(_seed())

KENGERI = (12.9177, 77.4838)


def pytest_sessionfinish(session, exitstatus):
    drop_database(DATABASE_URL)


@pytest.fixture(autouse=True)
async def clean_db():
    await truncate_all(db.engine, ["issue_events", "issue_votes", "reports", "issues", "wards", "boundary_datasets",
                                    "positions", "office_wards", "offices", "routing_rules", "agencies",
                                    "directory_imports", "outbound_mails", "digest_runs", "outbox_events"])
    yield
    await db.engine.dispose()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


class Citizen:
    def __init__(self, client: AsyncClient, nickname: str) -> None:
        self.id = uuid.uuid4()
        self.client = client
        self.headers = {"Authorization": f"Bearer {create_access_token(self.id, nickname)}"}

    async def report(self, category="road_damage", lat=KENGERI[0], lng=KENGERI[1], **extra):
        body = {"category_id": category, "title": "Large pothole near bus stand", "description": "Deep pothole",
                "severity": "high", "lat": lat, "lng": lng, "language": "en", "source": "voice", **extra}
        return await self.client.post("/api/issues/reports", json=body, headers=self.headers)

    async def vote(self, issue_id: str, vote: str):
        return await self.client.post(f"/api/issues/{issue_id}/votes", json={"vote": vote}, headers=self.headers)


@pytest.fixture
def citizen(client):
    return lambda nickname="citizen": Citizen(client, nickname)


def metres_north(lat: float, metres: float) -> float:
    return lat + metres / 111_320.0
