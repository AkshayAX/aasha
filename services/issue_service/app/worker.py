"""The issue-service background worker (one process, `python -m app.cli worker`):

* every few seconds: relay domain events from the outbox (points and badges update almost immediately)
* every minute: build digests that are due (only with DIGEST_AUTO_SEND) and send queued mail

Stops cleanly on SIGTERM / SIGINT. Safe to run more than one: the relay takes an advisory lock, digest periods
are claimed once and mail rows are locked.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import time

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import digest, events, mailer

log = logging.getLogger(__name__)


async def run(session_factory: async_sessionmaker[AsyncSession], *, events_url: str, dcfg: digest.DigestConfig,
              mcfg: mailer.MailConfig, schedule: mailer.Schedule, events_every_s: float = 2,
              mail_every_s: float = 60) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    transport = mailer.build_transport(mcfg)
    log.warning("worker started: events -> %s every %ss; mail transport=%s, digest auto-send=%s", events_url,
                events_every_s, transport.name, "on" if schedule.enabled else "off")
    last_mail = 0.0
    built: set[tuple[str, str]] = set()
    async with httpx.AsyncClient(timeout=15) as client:
        while not stop.is_set():
            try:
                result = await events.relay(session_factory, client, events_url)
                if result.get("sent"):
                    log.info("events relayed: %s", result)
            except Exception:
                log.exception("event relay failed; retrying next tick")
            if time.monotonic() - last_mail >= mail_every_s:
                last_mail = time.monotonic()
                try:
                    await mailer.tick(session_factory, transport, dcfg, mcfg, schedule, built)
                except Exception:
                    log.exception("mail tick failed; retrying next minute")
            try:
                await asyncio.wait_for(stop.wait(), timeout=events_every_s)
            except TimeoutError:
                pass
    log.warning("worker stopped")
