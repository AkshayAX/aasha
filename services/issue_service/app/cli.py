"""Operational commands, run as one-shot jobs (not in the web process):

    python -m app.cli migrate                      # alembic upgrade head
    python -m app.cli seed                         # reference data (categories, areas, officers) + demo issues
    python -m app.cli bootstrap                    # migrate + seed + autoload ward boundaries (compose runs this)
    python -m app.cli revision "msg"               # autogenerate a new migration from the models
    python -m app.cli boundaries fetch [KEY...]    # download pinned boundary files, verify checksums
    python -m app.cli boundaries load [KEY...] [--states 29,33|all]   # publish a new version into PostGIS
    python -m app.cli boundaries status            # loaded dataset versions
    python -m app.cli regions refresh              # state / district / city of every issue (region pages)
    python -m app.cli directory sync               # offices from the ward layer + reference/directory/*.csv
    python -m app.cli directory import contacts FILE [--replace] [--apply]   # same checks as the admin upload
    python -m app.cli digest preview|run daily|monthly [--period YYYY-MM-DD] [--again]
    python -m app.cli mail send       # send queued mail once
    python -m app.cli worker          # long-running: relay domain events, digests on schedule, send mail
    python -m app.cli events backfill # emit events for history from before the outbox (idempotent)
"""
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from alembic import command

from aasha_common.migrations import alembic_config, upgrade

from . import boundaries, digest, directory, mailer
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
    """Best effort: a fresh clone gets urban wards for all of India; offline it still starts."""
    keys = [k.strip() for k in settings.boundaries_autoload.split(",") if k.strip()]
    for key in keys:
        try:
            await boundaries_load([key], _states(None))
        except Exception as exc:  # noqa: BLE001 - never block startup on optional reference data
            log.warning("could not load ward boundaries %s (%s); complaints will use the nearest locality", key, exc)


async def directory_sync(strict: bool = True, if_changed: bool = False) -> None:
    async with db.session_factory() as session:
        try:
            report = await directory.sync(session, include_demo=settings.seed_demo_data and settings.is_dev,
                                          demo_email=settings.directory_demo_email, if_changed=if_changed)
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


def _period(kind: str, value: str | None):
    from datetime import date, datetime

    today = datetime.now(settings.digest_config().tz).date()
    if kind == "daily":
        return date.fromisoformat(value) if value else today
    return (date.fromisoformat(value + "-01" if value and len(value) == 7 else value) if value
            else digest.previous_month(today)).replace(day=1)


async def digest_cmd(action: str, kind: str, period: str | None, again: bool) -> None:
    async with db.session_factory() as session:
        day = _period(kind, period)
        if action == "preview":
            result = await digest.preview(session, kind, day, settings.digest_config())
        else:
            result = await digest.enqueue(session, kind, day, settings.digest_config(), actor="cli", again=again)
    print(json.dumps(result, default=str, ensure_ascii=False, indent=2))


async def mail_send() -> None:
    cfg = settings.mail_config()
    print(json.dumps(await mailer.send_due(db.session_factory, mailer.build_transport(cfg), cfg)))


async def worker() -> None:
    from . import worker as background

    await background.run(db.session_factory, events_url=f"{settings.user_service_url}/internal/events",
                         dcfg=settings.digest_config(), mcfg=settings.mail_config(), schedule=settings.schedule())


async def events_backfill() -> None:
    from . import events

    async with db.session_factory() as session:
        log.warning("events backfilled: %s", await events.backfill(session))


async def regions_refresh() -> None:
    from . import regions

    async with db.session_factory() as session:
        changed = await regions.refresh(session)
        await session.commit()
    log.warning("issue regions refreshed: %s changed", changed)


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
    r = sub.add_parser("regions", help="recompute the state / district / city of every issue")
    r.add_argument("action", choices=["refresh"])
    d = sub.add_parser("directory")
    d.add_argument("action", choices=["sync", "import"])
    d.add_argument("kind", nargs="?", choices=list(directory.FILE_SPECS))
    d.add_argument("file", nargs="?")
    d.add_argument("--replace", action="store_true", help="clear contacts of posts missing from the file")
    d.add_argument("--apply", action="store_true", help="save (default: dry run)")
    g = sub.add_parser("digest")
    g.add_argument("action", choices=["preview", "run"])
    g.add_argument("kind", choices=list(digest.KINDS))
    g.add_argument("--period", help="daily: YYYY-MM-DD (default today); monthly: YYYY-MM (default last month)")
    g.add_argument("--again", action="store_true", help="build again even if this period was already sent")
    m = sub.add_parser("mail")
    m.add_argument("action", choices=["send"])
    sub.add_parser("worker")
    ev = sub.add_parser("events")
    ev.add_argument("action", choices=["backfill"])
    args = parser.parse_args(argv[1:] or ["bootstrap"])

    if args.cmd == "revision":
        command.revision(alembic_config(SERVICE_DIR, settings.database_url), message=args.message, autogenerate=True)
    elif args.cmd == "migrate":
        migrate()
    elif args.cmd == "seed":
        asyncio.run(_run(seed()))
    elif args.cmd == "bootstrap":
        migrate()
        asyncio.run(_run(seed(), autoload(), directory_sync(strict=False, if_changed=True), regions_refresh(),
                         events_backfill()))
    elif args.cmd == "directory" and args.action == "import":
        if not (args.kind and args.file):
            parser.error("directory import needs KIND and FILE")
        asyncio.run(_run(directory_import(args.kind, Path(args.file), args.replace, args.apply)))
    elif args.cmd == "directory":
        asyncio.run(_run(directory_sync()))
    elif args.cmd == "regions":
        asyncio.run(_run(regions_refresh()))
    elif args.cmd == "digest":
        asyncio.run(_run(digest_cmd(args.action, args.kind, args.period, args.again)))
    elif args.cmd == "mail":
        asyncio.run(_run(mail_send()))
    elif args.cmd == "events":
        asyncio.run(_run(events_backfill()))
    elif args.cmd == "worker":
        asyncio.run(_run(worker()))
    elif args.cmd == "boundaries":
        keys = args.keys or list(boundaries.DATASETS)
        for k in keys:
            boundaries.dataset(k)  # validate early
        if args.action == "fetch":
            asyncio.run(boundaries_fetch(keys))
        elif args.action == "load":
            asyncio.run(_run(boundaries_load(keys, _states(args.states)), regions_refresh()))
        else:
            asyncio.run(_run(boundaries_status()))
    else:
        parser.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv)
