"""funds-service: donations in (via a payment provider) and spending out, published as an open ledger.

Rules this service enforces:
* Card / UPI / bank details never reach Aasha: the provider's checkout collects them.
* A donation counts only after the provider confirms it server-side (signed callback or signed webhook).
* Indian donors only (FCRA): donors declare it, and any payment the provider marks international is refunded.
* Demo, test and live money never share a ledger: each entry records the payment mode it was made in.
* Nothing is edited or deleted: donations change status; a spending entry can be voided, with a reason, and stays
  visible as voided.
* Donor emails are never published; names only when the donor opts in.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user, require_admin
from aasha_common.config import BaseServiceSettings
from aasha_common.db import Database
from aasha_common.pagination import after, decode_cursor, page_of

from .models import Donation, SpendingEntry, WebhookEvent
from .providers import Demo, PaymentInfo, Provider, ProviderError, Razorpay, payment_from_entity

log = logging.getLogger(__name__)
FOREIGN_REFUND_REASON = "Refunded: Aasha can accept donations only from Indian sources (FCRA)"
CATEGORIES = ("hosting", "ai", "sms", "email", "maps", "domain", "legal", "accounting", "design", "outreach",
              "payment_fees", "other")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


class Settings(BaseServiceSettings):
    service_name: str = "funds-service"
    funds_provider: Literal["demo", "razorpay"] = "demo"
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    razorpay_webhook_secret: str | None = None
    funds_min_rupees: int = 10
    funds_max_rupees: int = 100_000
    # Who receives the money. Until an entity is registered these stay empty and the pages say so.
    org_legal_name: str | None = None      # e.g. "Aasha Civic Foundation"
    org_registration: str | None = None    # e.g. "Section 8 company, CIN U00000KA2027NPL000000"
    org_80g: str | None = None             # 80G registration number; empty = donations are not tax-deductible
    org_contact_email: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


def build_provider(s: Settings) -> Provider:
    if s.funds_provider == "razorpay":
        return Razorpay(s.razorpay_key_id or "", s.razorpay_key_secret or "", s.razorpay_webhook_secret or None)
    if not s.is_dev:
        raise RuntimeError("FUNDS_PROVIDER=demo simulates payments and is refused outside development")
    return Demo()


provider: Provider = build_provider(settings)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await db.dispose()


app = create_app(settings, title="Aasha funds-service", lifespan=lifespan, ready_checks={"database": db.ping})
router = APIRouter(prefix="/api/funds", tags=["funds"])
admin = APIRouter(prefix="/api/funds/admin", dependencies=[Depends(require_admin)], tags=["admin"])


def rupees(paise: int) -> float:
    return round(paise / 100, 2)


# --------------------------------------------------------------------------- schemas
class DonationIn(BaseModel):
    amount_rupees: int = Field(ge=1)
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=254)
    show_name: bool = False
    indian_declaration: bool

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL.match(v):
            raise ValueError("enter a valid email address")
        return v


class CheckoutIn(BaseModel):
    payment_id: str = Field(max_length=64)
    order_id: str = Field(max_length=64)
    signature: str = Field(default="", max_length=256)


class SpendingIn(BaseModel):
    spent_on: date
    category: Literal[CATEGORIES]  # type: ignore[valid-type]
    description: str = Field(min_length=3, max_length=255)
    payee: str = Field(min_length=2, max_length=120)
    amount_rupees: float = Field(gt=0, le=10_000_000)
    proof_url: str | None = Field(default=None, max_length=512)

    @field_validator("proof_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v and not v.startswith("https://"):
            raise ValueError("proof_url must be an https:// link to the invoice or receipt")
        return v or None


class VoidIn(BaseModel):
    reason: str = Field(min_length=5, max_length=255)


def receipt_out(d: Donation) -> dict:
    return {"id": d.id, "receipt_number": d.receipt_number, "status": d.status, "amount": rupees(d.amount_paise),
            "currency": d.currency, "name": d.donor_name, "paid_at": d.paid_at, "method": d.method,
            "failure_reason": d.failure_reason, **org_out()}


def org_out() -> dict:
    return {"org": {"name": settings.org_legal_name, "registration": settings.org_registration,
                    "tax_deductible": bool(settings.org_80g), "registration_80g": settings.org_80g,
                    "contact_email": settings.org_contact_email}}


# --------------------------------------------------------------------------- settling a payment
async def settle(session: AsyncSession, donation: Donation, info: PaymentInfo) -> Donation:
    """Apply what the provider says about a payment. Safe to call any number of times, from either path."""
    if donation.payment_id == info.payment_id and (
            donation.status == "refunded" or (donation.status in ("paid", "failed") and info.status != "refunded")):
        return donation   # already applied (the callback and the webhook both arrive); only a refund moves on
    if info.order_id and info.order_id != donation.order_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Payment belongs to another order")
    if info.status == "authorized":           # not auto-captured: capture it, unless it must be refunded anyway
        if not info.international:
            info = await provider.capture(info.payment_id, donation.amount_paise)
    donation.payment_id, donation.method = info.payment_id, info.method
    if info.amount_paise != donation.amount_paise:
        donation.status, donation.failure_reason = "failed", "Amount does not match the order"
        log.error("donation %s: paid %s, expected %s", donation.id, info.amount_paise, donation.amount_paise)
    elif info.international:
        if info.status == "captured":
            await provider.refund(info.payment_id, info.amount_paise, FOREIGN_REFUND_REASON)
        donation.status, donation.failure_reason = "refunded", FOREIGN_REFUND_REASON
        donation.refunded_at = datetime.now(UTC)
    elif info.status == "captured":
        donation.status, donation.paid_at = "paid", donation.paid_at or datetime.now(UTC)
    elif info.status == "refunded":
        donation.status, donation.refunded_at = "refunded", datetime.now(UTC)
    elif info.status == "failed":
        donation.status, donation.failure_reason = "failed", (info.error or "Payment failed")[:255]
    await session.commit()
    return donation


async def _locked(session: AsyncSession, **where) -> Donation | None:
    query = select(Donation).with_for_update()
    for k, v in where.items():
        query = query.where(getattr(Donation, k) == v)
    return await session.scalar(query)


# --------------------------------------------------------------------------- public
@router.get("/config")
async def config() -> dict:
    return {"provider": provider.name, "mode": provider.mode, "webhooks": provider.webhooks,
            "key_id": provider.public_key, "currency": "INR",
            "min_rupees": settings.funds_min_rupees, "max_rupees": settings.funds_max_rupees,
            "presets": [100, 250, 500, 1000, 2500], **org_out()}


@router.post("/donations", status_code=status.HTTP_201_CREATED)
async def create_donation(body: DonationIn, user: CurrentUser | None = Depends(optional_user),
                          session: AsyncSession = Depends(db.session)) -> dict:
    if not body.indian_declaration:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Aasha can accept donations only from Indian citizens and Indian sources (FCRA).")
    if not settings.funds_min_rupees <= body.amount_rupees <= settings.funds_max_rupees:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"Donations are ₹{settings.funds_min_rupees} to ₹{settings.funds_max_rupees:,}.")
    d = Donation(provider=provider.name, mode=provider.mode, amount_paise=body.amount_rupees * 100,
                 donor_name=body.name,
                 donor_email=body.email, show_name=body.show_name, indian_declaration=True,
                 user_id=user.id if user else None)
    session.add(d)
    await session.flush()
    try:
        d.order_id = await provider.create_order(d.amount_paise, d.receipt_number, {"donation_id": str(d.id)})
    except ProviderError as exc:
        await session.rollback()
        log.error("could not create order: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment service is unavailable; try again") from exc
    await session.commit()
    return {"donation_id": d.id, "provider": provider.name, "mode": provider.mode, "key_id": provider.public_key,
            "order_id": d.order_id,
            "amount_paise": d.amount_paise, "currency": "INR", "receipt_number": d.receipt_number,
            "prefill": {"name": d.donor_name, "email": d.donor_email}}


@router.post("/donations/{donation_id}/checkout")
async def checkout_callback(donation_id: uuid.UUID, body: CheckoutIn,
                            session: AsyncSession = Depends(db.session)) -> dict:
    """The browser's success callback. Trusted only after the signature check and a server-side lookup."""
    d = await _locked(session, id=donation_id)
    if d is None or d.order_id != body.order_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such donation")
    if not provider.verify_checkout(body.order_id, body.payment_id, body.signature):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Payment signature does not verify")
    try:
        info = await provider.fetch_payment(body.payment_id)
    except ProviderError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not confirm the payment yet; it will be "
                            "confirmed automatically") from exc
    return receipt_out(await settle(session, d, info))


@router.post("/donations/{donation_id}/demo-pay")
async def demo_pay(donation_id: uuid.UUID, session: AsyncSession = Depends(db.session)) -> dict:
    """Demo provider only: what the real checkout would do (pay, then call back)."""
    if not isinstance(provider, Demo):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available")
    d = await _locked(session, id=donation_id)
    if d is None or d.status != "created":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No pending donation")
    return receipt_out(await settle(session, d, provider.pay(d.order_id, d.amount_paise)))


@router.get("/donations/{donation_id}")
async def donation_receipt(donation_id: uuid.UUID, session: AsyncSession = Depends(db.session)) -> dict:
    """Receipt for the donor (the id is an unguessable UUID, shown only to the person who paid)."""
    d = await session.get(Donation, donation_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such donation")
    return receipt_out(d)


@router.post("/webhooks/razorpay", include_in_schema=False)
async def razorpay_webhook(request: Request, session: AsyncSession = Depends(db.session)) -> dict:
    if not provider.webhooks:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhooks are not configured")
    body = await request.body()
    if not provider.verify_webhook(body, request.headers.get("x-razorpay-signature", "")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature")
    event = await request.json()
    event_id = request.headers.get("x-razorpay-event-id") or f"{event.get('event')}:{event.get('created_at')}"
    fresh = await session.scalar(insert(WebhookEvent).values(
        id=event_id[:80], provider="razorpay", type=event.get("event", "")[:64], payload=event)
        .on_conflict_do_nothing().returning(WebhookEvent.id))
    if fresh is None:
        return {"status": "duplicate"}
    entity = (event.get("payload", {}).get("payment") or {}).get("entity")
    note = "ignored"
    if entity and event.get("event") in ("payment.captured", "payment.authorized", "payment.failed",
                                         "refund.processed"):
        info = payment_from_entity(entity)
        if event["event"] == "refund.processed":
            info = PaymentInfo(**(info.__dict__ | {"status": "refunded"}))
        d = await _locked(session, order_id=info.order_id) if info.order_id else None
        if d is not None:
            await settle(session, d, info)
            note = f"donation {d.id}: {d.status}"
        else:
            note = "no matching donation"
    await session.execute(WebhookEvent.__table__.update().where(WebhookEvent.id == event_id[:80])
                          .values(note=note))
    await session.commit()
    return {"status": "ok"}


LEDGER_PAGE = 20


def _donation_row(d: Donation) -> dict:
    return {"receipt_number": d.receipt_number, "date": d.paid_at.date(), "amount": rupees(d.amount_paise),
            "name": d.donor_name if d.show_name else None}


def _spending_row(s: SpendingEntry) -> dict:
    return {"id": s.id, "date": s.spent_on, "category": s.category, "description": s.description,
            "payee": s.payee, "amount": rupees(s.amount_paise), "proof_url": s.proof_url,
            "voided": s.voided_at is not None, "void_reason": s.void_reason}


async def _donations_page(session: AsyncSession, cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
    key = decode_cursor(cursor, "donations", ("datetime", "uuid"))
    stmt = select(Donation).where(Donation.status == "paid", Donation.mode == provider.mode)
    if key is not None:
        stmt = stmt.where(after((Donation.paid_at, Donation.id), key))
    rows = (await session.scalars(stmt.order_by(Donation.paid_at.desc(), Donation.id.desc()).limit(limit + 1))).all()
    items, nxt = page_of(rows, limit, "donations", lambda d: (d.paid_at, d.id))
    return [_donation_row(d) for d in items], nxt


async def _spending_page(session: AsyncSession, cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
    key = decode_cursor(cursor, "spending", ("date", "int"))
    stmt = select(SpendingEntry).where(SpendingEntry.mode == provider.mode)
    if key is not None:
        stmt = stmt.where(after((SpendingEntry.spent_on, SpendingEntry.id), key))
    rows = (await session.scalars(stmt.order_by(SpendingEntry.spent_on.desc(), SpendingEntry.id.desc())
                                  .limit(limit + 1))).all()
    items, nxt = page_of(rows, limit, "spending", lambda e: (e.spent_on, e.id))
    return [_spending_row(e) for e in items], nxt


async def _ledger(session: AsyncSession) -> dict:
    """Totals and monthly sums are computed in SQL; the entries themselves come a page at a time."""
    paid = (Donation.status == "paid") & (Donation.mode == provider.mode)
    live = (SpendingEntry.mode == provider.mode) & SpendingEntry.voided_at.is_(None)
    received, donations, donors = (await session.execute(
        select(func.coalesce(func.sum(Donation.amount_paise), 0), func.count(),
               func.count(func.distinct(func.lower(Donation.donor_email)))).where(paid))).one()
    spent, expenses = (await session.execute(
        select(func.coalesce(func.sum(SpendingEntry.amount_paise), 0), func.count()).where(live))).one()
    d_month = func.to_char(Donation.paid_at, "YYYY-MM")
    s_month = func.to_char(SpendingEntry.spent_on, "YYYY-MM")
    months: dict[str, dict[str, int]] = defaultdict(lambda: {"received": 0, "spent": 0, "donations": 0})
    for m, total, n in (await session.execute(
            select(d_month, func.sum(Donation.amount_paise), func.count()).where(paid).group_by(d_month))).all():
        months[m]["received"], months[m]["donations"] = total, n
    for m, total in (await session.execute(
            select(s_month, func.sum(SpendingEntry.amount_paise)).where(live).group_by(s_month))).all():
        months[m]["spent"] = total
    by_category = (await session.execute(
        select(SpendingEntry.category, func.sum(SpendingEntry.amount_paise)).where(live)
        .group_by(SpendingEntry.category).order_by(func.sum(SpendingEntry.amount_paise).desc()))).all()
    donation_items, donations_next = await _donations_page(session, None, LEDGER_PAGE)
    spending_items, spending_next = await _spending_page(session, None, LEDGER_PAGE)
    return {
        "currency": "INR",
        "totals": {"received": rupees(received), "spent": rupees(spent), "balance": rupees(received - spent),
                   "donations": donations, "donors": donors, "expenses": expenses},
        "months": [{"month": k, "received": rupees(v["received"]), "spent": rupees(v["spent"]),
                    "donations": v["donations"]} for k, v in sorted(months.items(), reverse=True)],
        "spent_by_category": [{"category": c, "amount": rupees(v)} for c, v in by_category],
        "donations": donation_items, "donations_next_cursor": donations_next,
        "spending": spending_items, "spending_next_cursor": spending_next,
        "mode": provider.mode, "updated_at": datetime.now(UTC), **org_out(),
    }


@router.get("/ledger")
async def ledger(session: AsyncSession = Depends(db.session)) -> dict:
    """The public ledger: totals, months and the newest entries (older ones via the paged endpoints)."""
    return await _ledger(session)


@router.get("/ledger/donations")
async def ledger_donations(cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                           session: AsyncSession = Depends(db.session)) -> dict:
    items, nxt = await _donations_page(session, cursor, limit)
    return {"items": items, "next_cursor": nxt}


@router.get("/ledger/spending")
async def ledger_spending(cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                          session: AsyncSession = Depends(db.session)) -> dict:
    items, nxt = await _spending_page(session, cursor, limit)
    return {"items": items, "next_cursor": nxt}


def _csv_line(row: list) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerow(row)
    return buf.getvalue()


async def _ledger_csv_rows() -> AsyncIterator[str]:
    """Streams the whole ledger from server-side cursors: memory stays flat however long it grows. The
    session is opened here, not via Depends, because it must outlive the endpoint while the body streams."""
    yield _csv_line(["date", "type", "reference", "description", "party", "amount_inr", "status"])
    async with db.session_factory() as session:
        donations = await session.stream_scalars(
            select(Donation).where(Donation.status.in_(["paid", "refunded"]), Donation.mode == provider.mode)
            .order_by(Donation.paid_at, Donation.id).execution_options(yield_per=500))
        async for d in donations:
            yield _csv_line([(d.paid_at or d.created_at).date(), "donation", d.receipt_number, "Donation",
                             d.donor_name if d.show_name else "Anonymous", f"{rupees(d.amount_paise):.2f}",
                             d.status])
        spending = await session.stream_scalars(
            select(SpendingEntry).where(SpendingEntry.mode == provider.mode)
            .order_by(SpendingEntry.spent_on, SpendingEntry.id).execution_options(yield_per=500))
        async for e in spending:
            yield _csv_line([e.spent_on, "expense", f"AASHA-E-{e.id:06d}", f"{e.category}: {e.description}",
                             e.payee, f"-{rupees(e.amount_paise):.2f}",
                             "voided: " + (e.void_reason or "") if e.voided_at else "ok"])


@router.get("/ledger.csv")
async def ledger_csv() -> StreamingResponse:
    return StreamingResponse(_ledger_csv_rows(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="aasha-ledger.csv"'})


# --------------------------------------------------------------------------- admin
@admin.get("/donations")
async def admin_donations(cursor: str | None = Query(None, max_length=512), limit: int = Query(50, ge=1, le=100),
                          session: AsyncSession = Depends(db.session)) -> dict:
    """Every donation attempt, newest first (includes unpaid and failed ones), a page at a time."""
    key = decode_cursor(cursor, "admin-donations", ("datetime", "uuid"))
    stmt = select(Donation)
    if key is not None:
        stmt = stmt.where(after((Donation.created_at, Donation.id), key))
    rows = (await session.scalars(stmt.order_by(Donation.created_at.desc(), Donation.id.desc())
                                  .limit(limit + 1))).all()
    page, nxt = page_of(rows, limit, "admin-donations", lambda d: (d.created_at, d.id))
    return {"next_cursor": nxt, "items": [
        {"id": d.id, "receipt_number": d.receipt_number, "created_at": d.created_at, "paid_at": d.paid_at,
         "amount": rupees(d.amount_paise), "status": d.status, "name": d.donor_name, "email": d.donor_email,
         "show_name": d.show_name, "provider": d.provider, "mode": d.mode, "payment_id": d.payment_id,
         "method": d.method, "failure_reason": d.failure_reason} for d in page]}


@admin.post("/spending", status_code=status.HTTP_201_CREATED)
async def add_spending(body: SpendingIn, user: CurrentUser = Depends(require_admin),
                       session: AsyncSession = Depends(db.session)) -> dict:
    if body.spent_on > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "spent_on can't be in the future")
    entry = SpendingEntry(mode=provider.mode, spent_on=body.spent_on, category=body.category,
                          description=body.description.strip(),
                          payee=body.payee.strip(), amount_paise=round(body.amount_rupees * 100),
                          proof_url=body.proof_url, created_by=user.nickname)
    session.add(entry)
    await session.commit()
    log.warning("spending %s added by %s: %s paise", entry.id, user.nickname, entry.amount_paise)
    return {"id": entry.id}


@admin.post("/spending/{entry_id}/void")
async def void_spending(entry_id: int, body: VoidIn, user: CurrentUser = Depends(require_admin),
                        session: AsyncSession = Depends(db.session)) -> dict:
    entry = await session.get(SpendingEntry, entry_id, with_for_update=True)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry")
    if entry.voided_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already voided")
    entry.voided_at, entry.voided_by, entry.void_reason = datetime.now(UTC), user.nickname, body.reason.strip()
    await session.commit()
    log.warning("spending %s voided by %s: %s", entry.id, user.nickname, entry.void_reason)
    return {"id": entry.id, "voided": True}


@admin.get("/summary")
async def admin_summary(session: AsyncSession = Depends(db.session)) -> dict:
    counts = dict((await session.execute(select(Donation.status, func.count()).group_by(Donation.status))).all())
    return {"provider": provider.name, "mode": provider.mode, "webhooks": provider.webhooks, "by_status": counts,
            "categories": list(CATEGORIES)}


app.include_router(admin)
app.include_router(router)
