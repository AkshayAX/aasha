"""Async SQLAlchemy engine/session helpers."""
import asyncio
import logging
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str, pool_size: int = 10, max_overflow: int = 10) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url, pool_size=pool_size, max_overflow=max_overflow, pool_pre_ping=True
        )
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)

    async def wait_until_ready(self, attempts: int = 30, delay: float = 2.0) -> None:
        for i in range(1, attempts + 1):
            try:
                async with self.engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                return
            except Exception as exc:  # noqa: BLE001 - we retry on any connection failure
                log.warning("database not ready (%s/%s): %s", i, attempts, exc)
                await asyncio.sleep(delay)
        raise RuntimeError("database never became ready")

    async def create_tables(self, metadata, lock_id: int) -> None:
        """Create the service's own tables. An advisory lock keeps concurrent replicas safe.

        Prototype choice: `create_all` instead of Alembic migrations (see README "Scaling").
        """
        async with self.engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": lock_id})
            await conn.run_sync(metadata.create_all)

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session:
            yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
