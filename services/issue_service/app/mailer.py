"""Sending mail from the outbox (models.OutboundMail), and the digest scheduler.

Transports (MAIL_TRANSPORT):
* outbox (default): nothing leaves the machine; each mail is written as an .eml file you can open in any mail app
* smtp: any SMTP server with STARTTLS (Gmail app password, Brevo, Postmark...)
* ses: Amazon SES (credentials from the standard AWS environment variables / role)

Delivery is at-least-once with retries and backoff; a row is claimed with FOR UPDATE SKIP LOCKED, so several
workers never send the same mail. Permanent rejections (bad address, unverified sender) are not retried.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path
from typing import Any, ClassVar, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import digest
from .models import OutboundMail

log = logging.getLogger(__name__)
BACKOFF = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2),
           timedelta(hours=6)]
MAX_ATTEMPTS = len(BACKOFF) + 1


class PermanentError(Exception):
    """The provider refused this message for good: retrying will not help."""


@dataclass(frozen=True)
class MailConfig:
    transport: str = "outbox"
    mail_from: str = "Aasha <noreply@aasha.invalid>"
    reply_to: str | None = None
    outbox_dir: str = "/data/mail-outbox"
    upload_dir: str = "/data/uploads"
    rate_per_sec: float = 1.0
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    ses_region: str | None = None


# --------------------------------------------------------------------------- message
def build_message(mail: OutboundMail, cfg: MailConfig) -> EmailMessage:
    """HTML with a plain-text alternative, inline photos (development) and the CSV. EmailMessage refuses CR/LF in
    header values, so a subject or address can't inject headers."""
    msg = EmailMessage()
    msg["From"] = cfg.mail_from
    msg["To"] = mail.to_email
    msg["Subject"] = mail.subject
    if cfg.reply_to:
        msg["Reply-To"] = cfg.reply_to
    domain = parseaddr(cfg.mail_from)[1].rpartition("@")[2] or "aasha.invalid"
    msg["Message-ID"] = make_msgid("digest", domain=domain)
    msg["Date"] = formatdate(localtime=False)
    msg["Auto-Submitted"] = "auto-generated"           # RFC 3834: no auto-replies / vacation loops
    msg["X-Auto-Response-Suppress"] = "All"
    msg["List-Id"] = f"Aasha complaint digests <digests.{domain}>"
    msg["X-Aasha-Mail"] = str(mail.id)
    msg.set_content(mail.text_body)
    msg.add_alternative(mail.html, subtype="html")
    html_part = msg.get_payload()[-1]
    for img in mail.inline_images or []:
        data = _local_photo(img["url"], cfg)
        if data is not None:
            html_part.add_related(data, maintype="image", subtype=_subtype(img["url"]), cid=f"<{img['cid']}>",
                                  disposition="inline", filename=Path(img["url"]).name)
    for a in mail.attachments or []:
        maintype, _, subtype = a["content_type"].partition("/")
        msg.add_attachment(a["content"].encode(), maintype=maintype, subtype=subtype, filename=a["filename"])
    return msg


def _subtype(url: str) -> str:
    ext = Path(url).suffix.lower().lstrip(".")
    return {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp", "gif": "gif"}.get(ext, "jpeg")


def _local_photo(url: str, cfg: MailConfig) -> bytes | None:
    """`/api/issues/media/<key>` -> bytes from the upload volume (development storage). Never leaves it."""
    prefix = "/api/issues/media/"
    if not url.startswith(prefix):
        return None
    root = Path(cfg.upload_dir).resolve()
    path = (root / url[len(prefix):]).resolve()
    if root not in path.parents or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        return None
    return path.read_bytes()


# --------------------------------------------------------------------------- transports
class Transport(Protocol):
    name: str

    async def send(self, msg: EmailMessage) -> str: ...


class OutboxTransport:
    name = "outbox"

    def __init__(self, directory: str) -> None:
        self.dir = Path(directory)

    async def send(self, msg: EmailMessage) -> str:
        def write() -> str:
            self.dir.mkdir(parents=True, exist_ok=True)
            path = self.dir / f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{msg['X-Aasha-Mail']}.eml"
            path.write_bytes(msg.as_bytes())
            return path.name
        return await asyncio.to_thread(write)


class SmtpTransport:
    name = "smtp"

    def __init__(self, cfg: MailConfig) -> None:
        self.cfg = cfg

    async def send(self, msg: EmailMessage) -> str:
        import aiosmtplib

        try:
            await aiosmtplib.send(msg, hostname=self.cfg.smtp_host, port=self.cfg.smtp_port,
                                  username=self.cfg.smtp_user or None, password=self.cfg.smtp_password or None,
                                  start_tls=self.cfg.smtp_port != 465, use_tls=self.cfg.smtp_port == 465,
                                  timeout=30)
        except aiosmtplib.SMTPRecipientsRefused as exc:
            raise PermanentError(f"recipient refused: {exc}") from exc
        except aiosmtplib.SMTPResponseException as exc:
            if 500 <= exc.code < 600:
                raise PermanentError(f"{exc.code} {exc.message}") from exc
            raise
        return msg["Message-ID"]


class SesTransport:
    name = "ses"
    PERMANENT: ClassVar[frozenset[str]] = frozenset({
        "MessageRejected", "MailFromDomainNotVerifiedException", "ConfigurationSetDoesNotExistException",
        "AccountSendingPausedException", "InvalidParameterValue"})

    def __init__(self, region: str | None) -> None:
        import boto3
        from botocore.config import Config

        self.client = boto3.client("ses", region_name=region,
                                   config=Config(connect_timeout=10, read_timeout=30, retries={"max_attempts": 2}))

    async def send(self, msg: EmailMessage) -> str:
        from botocore.exceptions import ClientError

        try:
            r = await asyncio.to_thread(self.client.send_raw_email, RawMessage={"Data": msg.as_bytes()})
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in self.PERMANENT:
                raise PermanentError(f"{code}: {exc.response['Error'].get('Message', '')}") from exc
            raise
        return r["MessageId"]


_transports: dict[MailConfig, Transport] = {}


def transport_for(cfg: MailConfig) -> Transport:
    """One transport (and SES / boto3 client) per configuration, reused across requests."""
    if cfg not in _transports:
        _transports[cfg] = build_transport(cfg)
    return _transports[cfg]


def build_transport(cfg: MailConfig) -> Transport:
    if cfg.transport == "smtp":
        if not cfg.smtp_host:
            raise ValueError("MAIL_TRANSPORT=smtp needs SMTP_HOST")
        return SmtpTransport(cfg)
    if cfg.transport == "ses":
        return SesTransport(cfg.ses_region)
    return OutboxTransport(cfg.outbox_dir)


# --------------------------------------------------------------------------- delivery
async def send_due(session_factory: async_sessionmaker[AsyncSession], transport: Transport, cfg: MailConfig,
                   limit: int = 100, ids: list[Any] | None = None) -> dict[str, int]:
    """Send queued mails that are due (or just `ids`), one row lock at a time. Returns counts by outcome."""
    counts = {"sent": 0, "retry": 0, "failed": 0}
    for _ in range(limit):
        async with session_factory() as session:
            due = select(OutboundMail).where(OutboundMail.status == "queued",
                                             OutboundMail.next_attempt_at <= datetime.now(UTC))
            if ids is not None:
                due = due.where(OutboundMail.id.in_(ids))
            mail = await session.scalar(
                due.order_by(OutboundMail.next_attempt_at, OutboundMail.created_at)
                .limit(1).with_for_update(skip_locked=True))
            if mail is None:
                break
            mail.attempts += 1
            mail.transport = transport.name
            try:
                mail.provider_message_id = (await transport.send(build_message(mail, cfg)))[:200]
                mail.status, mail.sent_at, mail.last_error = "sent", datetime.now(UTC), None
                counts["sent"] += 1
            except PermanentError as exc:
                mail.status, mail.last_error = "failed", str(exc)[:2000]
                counts["failed"] += 1
                log.warning("mail %s to post %s rejected: %s", mail.id, mail.position_code, exc)
            except Exception as exc:  # noqa: BLE001 - network, throttling, outage: any failure is retried
                mail.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                if mail.attempts >= MAX_ATTEMPTS:
                    mail.status = "failed"
                    counts["failed"] += 1
                else:
                    mail.next_attempt_at = datetime.now(UTC) + BACKOFF[mail.attempts - 1]
                    counts["retry"] += 1
                log.warning("mail %s attempt %s failed: %s", mail.id, mail.attempts, mail.last_error)
            await session.commit()
        if cfg.rate_per_sec > 0:
            await asyncio.sleep(1 / cfg.rate_per_sec)
    return counts


# --------------------------------------------------------------------------- scheduler
@dataclass(frozen=True)
class Schedule:
    enabled: bool = False              # DIGEST_AUTO_SEND
    daily_at: time = time(8, 0)        # local time (DigestConfig.timezone)
    monthly_day: int = 1               # day of month the previous month's record goes out


def due_periods(now: datetime, schedule: Schedule, tz: Any) -> list[tuple[str, Any]]:
    """Which digests should exist by `now`: today's daily once past the send time, and last month's record
    from the monthly day on. Building is idempotent, so a worker that was down catches up on start."""
    local = now.astimezone(tz)
    if not schedule.enabled or local.time() < schedule.daily_at:
        return []
    due: list[tuple[str, Any]] = [("daily", local.date())]
    if local.day >= schedule.monthly_day:
        due.append(("monthly", digest.previous_month(local.date())))
    return due


async def tick(session_factory: async_sessionmaker[AsyncSession], transport: Transport,
               dcfg: digest.DigestConfig, mcfg: MailConfig, schedule: Schedule, built: set[tuple[str, str]]) -> None:
    """One mail round: build digests that are due (once per period per process; the database guards across
    processes), then send queued mail."""
    for kind, day in due_periods(datetime.now(UTC), schedule, dcfg.tz):
        period = digest.daily_period(day) if kind == "daily" else digest.monthly_period(day)
        if (kind, period) in built:
            continue
        async with session_factory() as session:
            result = await digest.enqueue(session, kind, day, dcfg)
        built.add((kind, period))
        if result["status"] == "queued":
            log.warning("digest %s %s queued: %s mails, held %s", kind, period, result["mails"],
                        result["held_for_review"])
    counts = await send_due(session_factory, transport, mcfg)
    if any(counts.values()):
        log.warning("mail: %s", counts)
