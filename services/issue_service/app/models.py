"""Issue domain model.

An *issue* is one real-world problem (a pothole). A *report* is one citizen saying it exists.
Many reports at the same place/category/time-window collapse into one issue.
Votes and events are append-only so history (close by mistake, reopen, recurrence) is never lost.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON, DateTime, Float, ForeignKey, Identity, Index, Integer, String, Text, func, text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from aasha_common.db import Base


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name_en: Mapped[str] = mapped_column(String(64))
    names: Mapped[dict] = mapped_column(JSON, default=dict)  # {"en": ..., "kn": ..., "hi": ...}
    spoken: Mapped[dict | None] = mapped_column(JSON)  # how it is said in a sentence, per language
    icon: Mapped[str] = mapped_column(String(8))
    department: Mapped[str] = mapped_column(String(64))
    dedup_radius_m: Mapped[int] = mapped_column(Integer)       # max intercept range for duplicates
    dedup_window_days: Mapped[int] = mapped_column(Integer)    # how far back a duplicate can match
    deletion_window_hours: Mapped[int] = mapped_column(Integer)  # reporter may withdraw within this
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=100)


class Area(Base):
    """Administrative area. `lgd_code` links to the Local Government Directory when known."""

    __tablename__ = "areas"
    __table_args__ = (Index("ix_areas_lat_lng", "lat", "lng"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120))
    names: Mapped[dict | None] = mapped_column(JSON)  # local-script names {"kn": ..., "hi": ...}
    kind: Mapped[str] = mapped_column(String(24), default="locality")
    city: Mapped[str] = mapped_column(String(80))
    district: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(80), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    lgd_code: Mapped[str | None] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16), default="seed")


class Officer(Base):
    """Responsible officer directory (demo data modelled on lgdirectory.gov.in)."""

    __tablename__ = "officers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), index=True)
    state: Mapped[str] = mapped_column(String(80))
    district: Mapped[str] = mapped_column(String(80))
    level: Mapped[str] = mapped_column(String(16))  # local (daily digest) | higher (monthly digest)
    department: Mapped[str] = mapped_column(String(64))
    designation: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160))
    phone: Mapped[str | None] = mapped_column(String(20))


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        Index("ix_issues_geo", "category_id", "lat", "lng"),
        Index("ix_issues_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[int] = mapped_column(Integer, Identity(), unique=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    title: Mapped[str] = mapped_column(String(160))  # English, for officials
    titles: Mapped[dict | None] = mapped_column(JSON)  # {"en": ..., "kn": ..., "hi": ...} for citizens
    description: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(8), default="medium")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    address: Mapped[str | None] = mapped_column(String(255))
    area_id: Mapped[int | None] = mapped_column(ForeignKey("areas.id"), index=True)
    photo_url: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved | withdrawn
    reporters_count: Mapped[int] = mapped_column(Integer, default=1)
    resolved_votes: Mapped[int] = mapped_column(Integer, default=0)
    unresolved_votes: Mapped[int] = mapped_column(Integer, default=0)
    reopened_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    created_by_nick: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    category: Mapped[Category] = relationship(lazy="joined")
    area: Mapped[Area | None] = relationship(lazy="joined")

    @property
    def code(self) -> str:
        return f"AAS-{self.number:05d}"


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        Index("uq_reports_issue_user_active", "issue_id", "user_id", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    user_nick: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text, default="")
    transcript: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(8), default="en")
    source: Mapped[str] = mapped_column(String(8), default="voice")  # voice | form
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    photo_url: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Vote(Base):
    """Append-only. A reporter's *latest* vote counts toward the majority."""

    __tablename__ = "issue_votes"
    __table_args__ = (Index("ix_votes_issue_user_time", "issue_id", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vote: Mapped[str] = mapped_column(String(12))  # resolved | unresolved
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IssueEvent(Base):
    """Timeline: reported, merged, voted_*, status_resolved, status_reopened, report_withdrawn..."""

    __tablename__ = "issue_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_nick: Mapped[str | None] = mapped_column(String(32))
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
