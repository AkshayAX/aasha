"""Operational commands, run as one-shot jobs (not in the web process):

    python -m app.cli migrate     # alembic upgrade head
    python -m app.cli seed        # demo accounts (only when SEED_DEMO_DATA=true)
    python -m app.cli bootstrap   # both, in order (what docker compose runs before the service)
    python -m app.cli revision "msg"  # autogenerate a new migration from the models
    python -m app.cli grant-admin PHONE   # give a registered user the admin role (revoke-admin to undo)
"""
import asyncio
import logging
import sys
from pathlib import Path

from alembic import command
from sqlalchemy import select

from aasha_common.demo import DEMO_USERS
from aasha_common.migrations import alembic_config, upgrade

from .main import db, settings
from .models import User
from .schemas import normalize_phone

log = logging.getLogger("user-service.cli")
SERVICE_DIR = Path(__file__).resolve().parent.parent
VERSION_TABLE = "alembic_version_user"


def migrate() -> None:
    upgrade(SERVICE_DIR, settings.database_url, version_table=VERSION_TABLE, marker_table="users")


async def seed() -> None:
    if not settings.seed_demo_data:
        log.info("SEED_DEMO_DATA is off: nothing to seed")
        return
    async with db.session_factory() as session:
        for u in DEMO_USERS:
            existing = await session.get(User, u["id"])
            if existing is not None and u.get("admin") and existing.role != "admin":
                existing.role = "admin"   # the demo admin account (demo data only)
            if existing is None:
                session.add(User(
                    id=u["id"], phone=u["phone"], real_name=u["real_name"], nickname=u["nickname"],
                    nickname_key=u["nickname"].lower(), preferred_language=u["language"], reputation=20,
                    role="admin" if u.get("admin") else "citizen",
                ))
        await session.commit()
    await db.dispose()
    log.info("demo accounts ready")


async def set_role(phone: str, role: str) -> None:
    async with db.session_factory() as session:
        user = await session.scalar(select(User).where(User.phone == normalize_phone(phone)))
        if user is None:
            sys.exit(f"no registered user with phone {phone}")
        user.role = role
        await session.commit()
    await db.dispose()
    log.warning("%s is now %s (takes effect at their next login)", user.nickname, role)


def main(argv: list[str]) -> None:
    cmd = argv[1] if len(argv) > 1 else "bootstrap"
    if cmd in {"grant-admin", "revoke-admin"}:
        if len(argv) < 3:
            sys.exit(f"usage: python -m app.cli {cmd} PHONE")
        asyncio.run(set_role(argv[2], "admin" if cmd == "grant-admin" else "citizen"))
        return
    if cmd == "revision":
        command.revision(alembic_config(SERVICE_DIR, settings.database_url),
                         message=argv[2] if len(argv) > 2 else "change", autogenerate=True)
        return
    if cmd in {"migrate", "bootstrap"}:
        migrate()
    if cmd in {"seed", "bootstrap"}:
        asyncio.run(seed())
    if cmd not in {"migrate", "seed", "bootstrap"}:
        sys.exit(f"unknown command {cmd!r}: use migrate | seed | bootstrap")


if __name__ == "__main__":
    main(sys.argv)
