"""Donations received and money spent. Amounts are integer paise; nothing is ever updated in place or deleted:
a donation moves created -> paid (or failed / refunded) and a spending entry can only be voided, with a reason."""
import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Identity, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from aasha_common.db import Base


class Donation(Base):
    __tablename__ = "donations"
    __table_args__ = (Index("ix_donations_status_paid_at", "status", "paid_at"),
                      CheckConstraint("amount_paise > 0", name="ck_donations_amount_positive"))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[int] = mapped_column(Integer, Identity(), unique=True)   # receipt number
    provider: Mapped[str] = mapped_column(String(16))                       # razorpay | demo
    mode: Mapped[str] = mapped_column(String(8), default="live", index=True)  # demo | test | live
    order_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    payment_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    amount_paise: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(12), default="created")      # created | paid | failed | refunded
    donor_name: Mapped[str] = mapped_column(String(120))
    donor_email: Mapped[str] = mapped_column(String(254))
    show_name: Mapped[bool] = mapped_column(Boolean, default=False)         # public ledger shows the name
    indian_declaration: Mapped[bool] = mapped_column(Boolean)               # FCRA: Indian donors only
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    method: Mapped[str | None] = mapped_column(String(24))                  # upi | card | netbanking | ...
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def receipt_number(self) -> str:
        return f"AASHA-D-{self.number:06d}"


class SpendingEntry(Base):
    __tablename__ = "spending_entries"
    __table_args__ = (CheckConstraint("amount_paise > 0", name="ck_spending_amount_positive"),)

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    spent_on: Mapped[date] = mapped_column(Date, index=True)
    mode: Mapped[str] = mapped_column(String(8), default="live", index=True)  # the ledger it belongs to
    category: Mapped[str] = mapped_column(String(24))
    description: Mapped[str] = mapped_column(String(255))
    payee: Mapped[str] = mapped_column(String(120))
    amount_paise: Mapped[int] = mapped_column(Integer)
    proof_url: Mapped[str | None] = mapped_column(String(512))   # invoice / receipt, public
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[str | None] = mapped_column(String(80))
    void_reason: Mapped[str | None] = mapped_column(String(255))


class WebhookEvent(Base):
    """Every payment-provider event, stored once (the provider retries; we process each event id once)."""
    __tablename__ = "webhook_events"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16))
    type: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    payload: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
