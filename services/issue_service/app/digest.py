"""Daily and monthly complaint digests for the responsible posts.

* Daily (each morning): every ward-level post that is the recipient for open complaints gets one mail listing
  them, newest first and then the longest pending.
* Monthly (start of the month, for the month just ended): zone Joint Commissioners and corporation
  Commissioners get their area's record: opened, resolved, still pending, per ward, plus the oldest pending.

A mail is an HTML message with a plain-text alternative and the full list as a CSV attachment. Photos are
thumbnails linking to the complaint's public page: hosted photos (S3 / CDN) are referenced by URL; photos on a
local disk (development) are embedded inline because a mail client cannot reach localhost.

Digests are rendered once into the outbox (models.OutboundMail) and sent by app.mailer. Recipients come from
the directory: only verified contacts, or demo placeholders in development. Nothing is guessed.
"""
from __future__ import annotations

import csv
import io
import statistics
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .directory import Responsibility, Step, responsible_for
from .models import DigestRun, Issue, OutboundMail
from .storage import thumb_url

KINDS = ("daily", "monthly")
MAX_ISSUES_LISTED = 25   # the mail lists this many; the CSV attachment always has all of them
TEMPLATES = Path(__file__).parent / "templates" / "mail"
_env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]),
                   trim_blocks=True, lstrip_blocks=True)
_text_env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=False, trim_blocks=True,
                        lstrip_blocks=True)


@dataclass(frozen=True)
class DigestConfig:
    public_base_url: str = "http://localhost:3000"
    timezone: str = "Asia/Kolkata"
    allow_demo: bool = False
    max_inline_photos: int = 8

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def base(self) -> str:
        return self.public_base_url.rstrip("/")

    @property
    def embed_local_photos(self) -> bool:
        """A mail client can't load images from localhost, so in development photos travel inside the mail."""
        return urlparse(self.public_base_url).hostname in {"localhost", "127.0.0.1", "::1"} or \
            (urlparse(self.public_base_url).hostname or "").endswith(".localhost")


@dataclass
class Digest:
    kind: str
    period: str
    period_label: str
    step: Step
    issues: list[Issue] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.step.position.code


def _local_day_start(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)


def daily_period(day: date) -> str:
    return day.isoformat()


def monthly_period(month_start: date) -> str:
    return month_start.strftime("%Y-%m")


def previous_month(today: date) -> date:
    return (today.replace(day=1) - timedelta(days=1)).replace(day=1)


# --------------------------------------------------------------------------- grouping
async def _responsibilities(session: AsyncSession, issues: list[Issue]) -> list[tuple[Issue, Responsibility]]:
    return [(i, await responsible_for(session, i)) for i in issues]


def _held_reason(r: Responsibility) -> str:
    return "needs_contact" if r.status == "routed" else r.status


async def build_daily(session: AsyncSession, day: date, cfg: DigestConfig) -> tuple[list[Digest], dict[str, int]]:
    """Open complaints grouped by their first deliverable post (ward level first, escalating if a post has no
    contact). Complaints with nobody to send to are counted in `held`."""
    issues = list((await session.scalars(
        select(Issue).where(Issue.status == "open").order_by(Issue.created_at))).unique().all())
    digests: dict[str, Digest] = {}
    held: dict[str, int] = {}
    for issue, r in await _responsibilities(session, issues):
        to = r.recipient(allow_demo=cfg.allow_demo)
        if to is None:
            held[_held_reason(r)] = held.get(_held_reason(r), 0) + 1
            continue
        d = digests.setdefault(to.position.code, Digest("daily", daily_period(day), day.strftime("%-d %B %Y"), to))
        d.issues.append(issue)
    return sorted(digests.values(), key=lambda d: d.key), held


async def build_monthly(session: AsyncSession, month_start: date, cfg: DigestConfig
                        ) -> tuple[list[Digest], dict[str, int]]:
    """Every deliverable senior general post (zone Joint Commissioner, corporation Commissioner) in a complaint's
    chain gets it in their monthly record: complaints opened or resolved in the month, or still open."""
    start = _local_day_start(month_start, cfg.tz)
    end = _local_day_start((month_start + timedelta(days=32)).replace(day=1), cfg.tz)
    issues = list((await session.scalars(select(Issue).where(
        Issue.created_at < end, Issue.status != "withdrawn",
        or_(Issue.status == "open", Issue.resolved_at >= start)).order_by(Issue.created_at))).unique().all())
    digests: dict[str, Digest] = {}
    held: dict[str, int] = {}
    label = month_start.strftime("%B %Y")
    for issue, r in await _responsibilities(session, issues):
        seniors = [s for s in r.chain if s.position.department == "general" and s.level >= 2 and
                   (s.deliverable or (cfg.allow_demo and s.demo_deliverable))]
        if not seniors:
            held[_held_reason(r)] = held.get(_held_reason(r), 0) + 1
            continue
        for s in seniors:
            digests.setdefault(s.position.code, Digest("monthly", monthly_period(month_start), label, s)
                               ).issues.append(issue)
    return sorted(digests.values(), key=lambda d: d.key), held


# --------------------------------------------------------------------------- rendering
def _days(since: datetime, now: datetime) -> int:
    return max(0, (now - since).days)


def _photo(issue: Issue, cfg: DigestConfig, inline: list[dict[str, str]]) -> str | None:
    """The <img src> for this complaint's photo: its URL when hosted, an inline part (cid:) in development.
    Mails use the 480 px thumbnail: a digest with a dozen photos stays a few hundred KB."""
    url = thumb_url(issue.photo_url)
    if not url:
        return None
    if url.startswith(("https://", "http://")):
        return url
    if not cfg.embed_local_photos:
        return cfg.base + url
    if len(inline) >= cfg.max_inline_photos:
        return None
    cid = f"photo{len(inline) + 1}.{issue.number}@aasha"
    inline.append({"cid": cid, "url": url})
    return f"cid:{cid}"


def _row(issue: Issue, cfg: DigestConfig, now: datetime, since: datetime | None, inline: list) -> dict[str, Any]:
    ward = issue.ward
    return {
        "code": issue.code, "title": issue.title, "category": issue.category.name_en,
        "ward": f"Ward {ward.number} {ward.name}" if ward else "",
        "address": issue.address or f"{issue.lat:.5f}, {issue.lng:.5f}",
        "reported": issue.created_at.astimezone(cfg.tz).strftime("%-d %b %Y"),
        "days_open": _days(issue.created_at, now), "citizens": issue.reporters_count,
        "reopened": issue.reopened_count, "status": issue.status,
        "new": since is not None and issue.created_at >= since,
        "link": f"{cfg.base}/issues/{issue.id}",
        "map": f"https://www.openstreetmap.org/?mlat={issue.lat:.6f}&mlon={issue.lng:.6f}#map=18/"
               f"{issue.lat:.6f}/{issue.lng:.6f}",
        "photo": _photo(issue, cfg, inline) if inline is not None else None,
        "photo_link": (issue.photo_url if (issue.photo_url or "").startswith("http")
                       else f"{cfg.base}{issue.photo_url}") if issue.photo_url else "",
        "lat": issue.lat, "lng": issue.lng,
    }


def _fmt_days(days: float) -> str:
    return "<1" if days < 1 else f"{days:.0f}" if days >= 10 else f"{days:.1f}"


def _csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    cols = ["code", "category", "title", "ward", "address", "lat", "lng", "reported", "days_open", "citizens",
            "reopened", "status", "link", "photo_link"]
    w.writerow(cols)
    for r in rows:
        w.writerow([r[c] for c in cols])
    return out.getvalue()


@dataclass
class Rendered:
    subject: str
    html: str
    text: str
    attachments: list[dict[str, str]]
    inline_images: list[dict[str, str]]


def render(d: Digest, cfg: DigestConfig, now: datetime | None = None) -> Rendered:
    now = now or datetime.now(UTC)
    p, office = d.step.position, d.step.office
    inline: list[dict[str, str]] = []
    demo = p.contact_status == "demo"
    ctx: dict[str, Any] = {
        "kind": d.kind, "period_label": d.period_label, "post": p.title, "holder": p.holder_name,
        "office": office.name, "demo": demo, "base": cfg.base, "max_listed": MAX_ISSUES_LISTED,
        "dashboard": f"{cfg.base}/dashboard", "generated": now.astimezone(cfg.tz).strftime("%-d %b %Y, %H:%M"),
    }
    if d.kind == "daily":
        since = now - timedelta(days=1)
        ordered = sorted(d.issues, key=lambda i: (i.created_at < since, -_days(i.created_at, now)))
        all_rows = [_row(i, cfg, now, since, None) for i in ordered]
        listed = [_row(i, cfg, now, since, inline) for i in ordered[:MAX_ISSUES_LISTED]]
        new = sum(r["new"] for r in all_rows)
        ctx |= {"rows": listed, "total": len(all_rows), "new": new,
                "over_30": sum(r["days_open"] > 30 for r in all_rows),
                "citizens": sum(r["citizens"] for r in all_rows),
                "oldest": max((r["days_open"] for r in all_rows), default=0)}
        subject = (f"{len(all_rows)} open complaint{'s' if len(all_rows) != 1 else ''}"
                   f"{f' ({new} new)' if new else ''} · {office.name} · {d.period_label}")
        csv_rows = all_rows
    else:
        month_start = datetime.strptime(d.period, "%Y-%m").date()
        start = _local_day_start(month_start, cfg.tz)
        end = _local_day_start((month_start + timedelta(days=32)).replace(day=1), cfg.tz)
        opened = [i for i in d.issues if start <= i.created_at < end]
        resolved = [i for i in d.issues if i.resolved_at and start <= i.resolved_at < end]
        pending = [i for i in d.issues if i.status == "open"]
        fix_days = [(i.resolved_at - i.created_at).total_seconds() / 86400 for i in resolved]
        wards: dict[str, dict[str, Any]] = {}
        for i in d.issues:
            w = wards.setdefault(f"{i.ward.number:>4} {i.ward.name}" if i.ward else "~", {
                "ward": f"Ward {i.ward.number} {i.ward.name}" if i.ward else "Unmapped",
                "opened": 0, "resolved": 0, "pending": 0, "oldest": 0})
            w["opened"] += i in opened
            w["resolved"] += i in resolved
            if i.status == "open":
                w["pending"] += 1
                w["oldest"] = max(w["oldest"], _days(i.created_at, now))
        oldest = sorted(pending, key=lambda i: i.created_at)[:10]
        ctx |= {"opened": len(opened), "resolved": len(resolved), "pending": len(pending),
                "median_fix": _fmt_days(statistics.median(fix_days)) if fix_days else None,
                "over_30": sum(_days(i.created_at, now) > 30 for i in pending),
                "wards": sorted(wards.values(), key=lambda w: (-w["pending"], w["ward"])),
                "rows": [_row(i, cfg, now, None, inline) for i in oldest]}
        subject = (f"Monthly record {d.period_label} · {office.name}: {len(opened)} opened, "
                   f"{len(resolved)} resolved, {len(pending)} pending")
        csv_rows = [_row(i, cfg, now, None, None) for i in sorted(d.issues, key=lambda i: i.created_at)]
    if demo:
        subject = f"[DEMO] {subject}"
    html = _env.get_template(f"{d.kind}.html").render(**ctx)
    text = _text_env.get_template(f"{d.kind}.txt").render(**ctx)
    attachment = {"filename": f"aasha-{d.kind}-{d.period}-{_slug(office.name)}.csv",
                  "content_type": "text/csv", "content": _csv(csv_rows)}
    return Rendered(subject[:300], html, text, [attachment], inline)


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in s.lower()).strip("-")[:60]


# --------------------------------------------------------------------------- enqueue
async def enqueue(session: AsyncSession, kind: str, period_day: date, cfg: DigestConfig, *, actor: str = "scheduler",
                  again: bool = False, only: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Build the digest for a period and put its mails in the outbox, once. The (kind, period, run) row is
    claimed first; if it already exists the period was built and nothing happens (unless `again`)."""
    builder, period = ((build_daily, daily_period(period_day)) if kind == "daily"
                       else (build_monthly, monthly_period(period_day)))
    run = 1
    if again:
        run = (await session.scalar(select(func.max(DigestRun.run)).where(
            DigestRun.kind == kind, DigestRun.period == period)) or 0) + 1
    claimed = await session.scalar(insert(DigestRun).values(
        kind=kind, period=period, run=run, actor=actor, mails=0, issues=0, held={})
        .on_conflict_do_nothing(constraint="uq_digest_runs_kind_period_run").returning(DigestRun.id))
    if claimed is None:
        await session.rollback()
        return {"kind": kind, "period": period, "status": "already built"}
    digests, held = await builder(session, period_day, cfg)
    if only is not None:   # an admin sending one post's digest (demo / re-send)
        digests = [d for d in digests if d.key == only]
    suffix = "" if run == 1 else f"#{run}"
    for d in digests:
        r = render(d, cfg, now)
        session.add(OutboundMail(
            idempotency_key=f"digest_{kind}:{period}{suffix}:{d.key}", kind=f"digest_{kind}", period=period,
            position_code=d.key, to_email=d.step.position.email, contact_status=d.step.position.contact_status,
            subject=r.subject, html=r.html, text_body=r.text, attachments=r.attachments,
            inline_images=r.inline_images, issue_count=len(d.issues)))
    row = await session.get(DigestRun, claimed)
    row.mails, row.issues, row.held = len(digests), sum(len(d.issues) for d in digests), held
    await session.commit()
    keys = [f"digest_{kind}:{period}{suffix}:{d.key}" for d in digests]
    ids = list(await session.scalars(select(OutboundMail.id).where(OutboundMail.idempotency_key.in_(keys))))
    return {"kind": kind, "period": period, "run": run, "status": "queued", "mails": len(digests),
            "issues": row.issues, "held_for_review": held, "mail_ids": ids}


async def preview(session: AsyncSession, kind: str, period_day: date, cfg: DigestConfig) -> dict[str, Any]:
    """What `enqueue` would send for this period, without writing anything. Recipient addresses are included:
    this is for admins only."""
    digests, held = await (build_daily if kind == "daily" else build_monthly)(session, period_day, cfg)
    return {"kind": kind, "period": daily_period(period_day) if kind == "daily" else monthly_period(period_day),
            "held_for_review": held,
            "mails": [{"position_code": d.key, "post": d.step.position.title, "holder": d.step.position.holder_name,
                       "office": d.step.office.name, "to": d.step.position.email,
                       "contact_status": d.step.position.contact_status, "issues": len(d.issues),
                       "subject": render(d, cfg).subject} for d in digests]}


async def render_one(session: AsyncSession, kind: str, period_day: date, position_code: str,
                     cfg: DigestConfig) -> Rendered | None:
    digests, _ = await (build_daily if kind == "daily" else build_monthly)(session, period_day, cfg)
    d = next((d for d in digests if d.key == position_code), None)
    return render(d, cfg) if d else None
