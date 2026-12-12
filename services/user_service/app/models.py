import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from aasha_common.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    real_name: Mapped[str] = mapped_column(String(120))
    nickname: Mapped[str] = mapped_column(String(32))
    nickname_key: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # lower-cased
    reputation: Mapped[int] = mapped_column(Integer, default=0)   # points: always the sum of points_ledger
    preferred_language: Mapped[str] = mapped_column(String(8), default="en")
    role: Mapped[str] = mapped_column(String(16), default="citizen", server_default="citizen")  # citizen | admin
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReputationEvent(Base):
    """LEGACY (before points were computed from domain events); kept for audit, no longer written."""

    __tablename__ = "reputation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(64))
    ref: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    phone: Mapped[str] = mapped_column(String(16), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    purpose: Mapped[str] = mapped_column(String(16))  # register | login
    payload: Mapped[dict | None] = mapped_column(JSON)  # pending registration details
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # resend cooldown


class OtpSend(Base):
    """Every code sent (or refused): the rate limits count these. Phones and IPs are stored only as keyed hashes."""
    __tablename__ = "otp_sends"
    __table_args__ = (Index("ix_otp_sends_phone_at", "phone_hash", "created_at"),
                      Index("ix_otp_sends_ip_at", "ip_hash", "created_at"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone_hash: Mapped[str] = mapped_column(String(64))
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12))          # sent | failed | test
    message_id: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --------------------------------------------------------------------------- rewards (app/rewards.py)
class ProcessedEvent(Base):
    """Inbox: each domain event is applied once, however many times it is delivered."""
    __tablename__ = "processed_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    type: Mapped[str] = mapped_column(String(48))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IssueReport(Base):
    """Read model built from report events: who reported which issue, first or not, with a photo or not."""
    __tablename__ = "issue_reports"

    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    issue_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    is_first: Mapped[bool] = mapped_column(Boolean)
    has_photo: Mapped[bool] = mapped_column(Boolean)
    withdrawn: Mapped[bool] = mapped_column(Boolean, default=False)


class PointsEntry(Base):
    """Append-only points ledger. (user, rule, ref) is unique: an award can't be granted twice. A withdrawal adds
    a 'reversal' row pointing at the entry it cancels; nothing is edited or deleted."""
    __tablename__ = "points_ledger"
    __table_args__ = (
        UniqueConstraint("user_id", "rule", "ref", name="uq_points_ledger_award"),
        Index("ix_points_ledger_user_rule", "user_id", "rule"),
        Index("ix_points_ledger_earned", "earned_at"),
        Index("ix_points_ledger_state_earned", "state_code", "earned_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rule: Mapped[str] = mapped_column(String(32))
    ref: Mapped[str] = mapped_column(String(80))            # what it was for (report / issue / entry id)
    points: Mapped[int] = mapped_column(Integer)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    issue_code: Mapped[str | None] = mapped_column(String(16))
    ward_id: Mapped[int | None] = mapped_column(Integer)
    state_code: Mapped[str | None] = mapped_column(String(4))
    reverses_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    note: Mapped[str | None] = mapped_column(String(64))    # e.g. "daily cap"
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    earned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserBadge(Base):
    """Badges are permanent once earned (a later reversal does not take them away)."""
    __tablename__ = "user_badges"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    badge: Mapped[str] = mapped_column(String(32), primary_key=True)
    tier: Mapped[int] = mapped_column(Integer, primary_key=True)   # 1 bronze, 2 silver, 3 gold
    awarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
