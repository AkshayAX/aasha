"""Operational commands, run as one-shot jobs (not in the web process):

    python -m app.cli migrate                      # alembic upgrade head
    python -m app.cli seed                         # reference data (categories, areas, officers) + demo issues
    python -m app.cli bootstrap                    # migrate + seed + autoload ward boundaries (compose runs this)
    python -m app.cli revision "msg"               # autogenerate a new migration from the models
    python -m app.cli boundaries fetch [KEY...]    # download pinned boundary files, verify checksums
    python -m app.cli boundaries load [KEY...] [--states 29,33|all]   # publish a new version into PostGIS
    python -m app.cli boundaries status            # loaded dataset versions
    python -m app.cli directory sync               # offices from the ward layer + reference/directory/*.csv
    python -m app.cli directory import contacts FILE [--replace] [--apply]   # same checks as the admin upload
"""
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from alembic import command

from aasha_common.migrations import alembic_config, upgrade

from . import boundaries, directory
from .main import db, geocoder, settings
from .seed import seed_demo_issues, seed_reference

log = logging.getLogger("issue-service.cli")
SERVICE_DIR = Path(__file__).resolve().parent.parent
VERSION_TABLE = "alembic_version_issue"


def migrate() -> None:
    upgrade(SERVICE_DIR, settings.database_url, version_table=VERSION_TABLE, marker_table="issues")


async def seed() -> None:
    """Reference data is always kept current (idempotent upsert); demo issues only with SEED_DEMO_DATA."""
    async with db.session_factory() as session:
        await seed_reference(session)
        if settings.seed_demo_data:
            await seed_demo_issues(session, geocoder)


def _states(value: str | None) -> set[str] | None:
    value = (value if value is not None else settings.boundaries_states).strip()
    return None if value in {"", "all"} else {s.strip() for s in value.split(",") if s.strip()}


async def boundaries_fetch(keys: list[str]) -> None:
    for key in keys:
        path = await boundaries.fetch(boundaries.dataset(key), Path(settings.boundaries_dir))
        log.info("%s ready: %s", key, path)


async def boundaries_load(keys: list[str], states: set[str] | None) -> None:
    for key in keys:
        ds = boundaries.dataset(key)
        path = await boundaries.fetch(ds, Path(settings.boundaries_dir))
        async with db.session_factory() as session:
            report = await boundaries.load(session, ds, path, states)
        print(json.dumps(report, default=str, ensure_ascii=False, indent=2))


async def boundaries_status() -> None:
    async with db.session_factory() as session:
        rows = await boundaries.status(session)
    print(json.dumps(rows, default=str, indent=2) if rows else "no boundary datasets loaded")


async def autoload() -> None:
    """Best effort: a fresh clone gets Bengaluru's wards; offline it still starts (wards stay 'unverified')."""
    keys = [k.strip() for k in settings.boundaries_autoload.split(",") if k.strip()]
    for key in keys:
        try:
            await boundaries_load([key], _states(None))
        except Exception as exc:  # noqa: BLE001 - never block startup on optional reference data
            log.warning("could not load ward boundaries %s (%s); complaints will use the nearest locality", key, exc)


async def directory_sync(strict: bool = True) -> None:
    async with db.session_factory() as session:
        try:
            report = await directory.sync(session, include_demo=settings.seed_demo_data and settings.is_dev,
                                          demo_email=settings.directory_demo_email)
        except directory.DirectoryError as exc:
            if strict:
                raise SystemExit(str(exc)) from exc
            log.error("directory not synced: %s", exc)
            return
    print(json.dumps(report, default=str, indent=2))


async def directory_import(kind: str, path: Path, replace: bool, apply: bool) -> None:
    content = await asyncio.to_thread(path.read_bytes)
    opts = {"mode": "replace" if replace else "update", "demo_email": settings.directory_demo_email}
    async with db.session_factory() as session:
        if apply:
            result = await directory.apply_upload(session, kind, content, actor="cli", filename=path.name,
                                                  demo=settings.seed_demo_data and settings.is_dev, **opts)
        else:
            result = await directory.plan_upload(session, kind, content, **opts)
    print(json.dumps(result, default=str, ensure_ascii=False, indent=2))
    if result["errors"]:
        raise SystemExit(1)


async def _run(*steps) -> None:
    try:
        for step in steps:
            await step
    finally:
        await db.dispose()


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd")
    for name in ("migrate", "seed", "bootstrap"):
        sub.add_parser(name)
    rev = sub.add_parser("revision")
    rev.add_argument("message", nargs="?", default="change")
    b = sub.add_parser("boundaries")
    b.add_argument("action", choices=["fetch", "load", "status"])
    b.add_argument("keys", nargs="*", help=f"datasets (default: all of {', '.join(boundaries.DATASETS)})")
    b.add_argument("--states", help='LGD state codes, e.g. "29,33", or "all" (default: BOUNDARIES_STATES)')
    d = sub.add_parser("directory")
    d.add_argument("action", choices=["sync", "import"])
    d.add_argument("kind", nargs="?", choices=list(directory.FILE_SPECS))
    d.add_argument("file", nargs="?")
    d.add_argument("--replace", action="store_true", help="clear contacts of posts missing from the file")
    d.add_argument("--apply", action="store_true", help="save (default: dry run)")
    args = parser.parse_args(argv[1:] or ["bootstrap"])

    if args.cmd == "revision":
        command.revision(alembic_config(SERVICE_DIR, settings.database_url), message=args.message, autogenerate=True)
    elif args.cmd == "migrate":
        migrate()
    elif args.cmd == "seed":
        asyncio.run(_run(seed()))
    elif args.cmd == "bootstrap":
        migrate()
        asyncio.run(_run(seed(), autoload(), directory_sync(strict=False)))
    elif args.cmd == "directory" and args.action == "import":
        if not (args.kind and args.file):
            parser.error("directory import needs KIND and FILE")
        asyncio.run(_run(directory_import(args.kind, Path(args.file), args.replace, args.apply)))
    elif args.cmd == "directory":
        asyncio.run(_run(directory_sync()))
    elif args.cmd == "boundaries":
        keys = args.keys or list(boundaries.DATASETS)
        for k in keys:
            boundaries.dataset(k)  # validate early
        if args.action == "fetch":
            asyncio.run(boundaries_fetch(keys))
        elif args.action == "load":
            asyncio.run(_run(boundaries_load(keys, _states(args.states))))
        else:
            asyncio.run(_run(boundaries_status()))
    else:
        parser.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv)
