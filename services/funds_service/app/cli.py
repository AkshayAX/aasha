"""Operational commands, run as one-shot jobs (not in the web process):

    python -m app.cli migrate     # alembic upgrade head
    python -m app.cli bootstrap   # what docker compose runs before the service (= migrate)
    python -m app.cli revision "msg"  # autogenerate a new migration from the models
"""
import sys
from pathlib import Path

from alembic import command

from aasha_common.migrations import alembic_config, upgrade

from .main import settings

SERVICE_DIR = Path(__file__).resolve().parent.parent
VERSION_TABLE = "alembic_version_funds"


def migrate() -> None:
    upgrade(SERVICE_DIR, settings.database_url, version_table=VERSION_TABLE, marker_table="donations")


def main(argv: list[str]) -> None:
    cmd = argv[1] if len(argv) > 1 else "bootstrap"
    if cmd in ("migrate", "bootstrap"):
        migrate()
    elif cmd == "revision":
        command.revision(alembic_config(SERVICE_DIR, settings.database_url),
                         message=argv[2] if len(argv) > 2 else "change", autogenerate=True)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
