"""Conversation memory: LangGraph's Postgres checkpointer, one thread per (user, conversation).

Any agent replica can serve any turn because the state lives in Postgres. If the database can't be
reached at startup we fall back to in-process memory (fine for a single dev replica) instead of failing.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

_SETUP_LOCK = 72_401  # advisory lock id: only one replica runs the checkpointer migrations at a time


def _conninfo(database_url: str) -> str:
    # SQLAlchemy URL ("postgresql+asyncpg://...") -> libpq URL for psycopg
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


class Memory:
    def __init__(self) -> None:
        self.saver: Any = None
        self.kind = "none"
        self._pool: Any = None

    async def open(self, database_url: str) -> None:
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import AsyncConnectionPool

            self._pool = AsyncConnectionPool(
                _conninfo(database_url), min_size=1, max_size=10, open=False,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            )
            await self._pool.open(wait=True, timeout=15)
            saver = AsyncPostgresSaver(self._pool)  # type: ignore[arg-type]
            async with self._pool.connection() as conn:
                await conn.execute("SELECT pg_advisory_lock(%s)", (_SETUP_LOCK,))
                try:
                    await saver.setup()
                finally:
                    await conn.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK,))
            self.saver, self.kind = saver, "postgres"
            log.info("Conversation memory: Postgres checkpointer ready")
        except Exception as exc:  # noqa: BLE001 - degrade, don't crash the service
            from langgraph.checkpoint.memory import InMemorySaver

            log.warning("Postgres checkpointer unavailable (%s); using in-process memory", exc)
            if self._pool is not None:
                await self._pool.close()
                self._pool = None
            self.saver, self.kind = InMemorySaver(), "memory"

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
