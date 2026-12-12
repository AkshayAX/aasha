"""Throw-away Postgres databases for integration tests.

TEST_DATABASE_URL points at a Postgres server (any database on it, e.g. .../postgres). Each test session
creates its own uniquely named database, migrates it with the service's real Alembic migrations, and
drops it at the end, so tests never touch development data and can run in parallel per service.
"""
from __future__ import annotations

import asyncio
import os
import uuid

import asyncpg
from sqlalchemy.engine import make_url


def _admin_dsn(url: str) -> str:
    u = make_url(url).set(drivername="postgresql", database="postgres")
    return u.render_as_string(hide_password=False)


def create_database(prefix: str) -> str:
    base = os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://aasha:aasha@localhost:5432/postgres")
    name = f"test_{prefix}_{uuid.uuid4().hex[:8]}"

    async def go() -> None:
        conn = await asyncpg.connect(_admin_dsn(base))
        try:
            await conn.execute(f'CREATE DATABASE "{name}"')
        finally:
            await conn.close()

    asyncio.run(go())
    return make_url(base).set(database=name).render_as_string(hide_password=False)


def drop_database(url: str) -> None:
    name = make_url(url).database

    async def go() -> None:
        conn = await asyncpg.connect(_admin_dsn(url))
        try:
            await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await conn.close()

    asyncio.run(go())


async def truncate_all(engine, tables: list[str]) -> None:
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
