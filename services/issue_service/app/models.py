"""Issue domain model.

An *issue* is one real-world problem (a pothole). A *report* is one citizen saying it exists.
Many reports at the same place/category/time-window collapse into one issue.
Votes and events are append-only so history (close by mistake, reopen, recurrence) is never lost.
"""
import uuid
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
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


class BoundaryDataset(Base):
    """One imported version of a boundary file (see app/boundaries.py). Old versions are kept, not overwritten."""

    __tablename__ = "boundary_datasets"
    # one row per (file, state selection): loading the same file for more states is a new version
    __table_args__ = (UniqueConstraint("key", "sha256", "states", name="uq_boundary_datasets_key_sha256_states",
                                       postgresql_nulls_not_distinct=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), index=True)       # registry key, e.g. gba_wards_2025
    title: Mapped[str] = mapped_column(String(160))
    version: Mapped[str] = mapped_column(String(32))               # source snapshot date
    source_url: Mapped[str] = mapped_column(String(512))
    licence: Mapped[str] = mapped_column(String(64))
    attribution: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    states: Mapped[str | None] = mapped_column(Text)                 # LGD state codes loaded; NULL = all states
    feature_count: Mapped[int] = mapped_column(Integer, default=0)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # replaced by a newer version


class Ward(Base):
    """An urban ward polygon. Point-in-polygon on `geom` (GiST) decides which ward a complaint belongs to."""

    __tablename__ = "wards"
    __table_args__ = (
        UniqueConstraint("dataset_id", "external_id", name="uq_wards_dataset_external"),
        Index("ix_wards_geom", "geom", postgresql_using="gist"),
        Index("ix_wards_current_state", "current", "state_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("boundary_datasets.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str] = mapped_column(String(64))           # stable key inside the dataset
    number: Mapped[str] = mapped_column(String(16))                # ward number as the city uses it
    name: Mapped[str] = mapped_column(String(160))
    names: Mapped[dict | None] = mapped_column(JSON)               # {"kn": ...}
    body: Mapped[str] = mapped_column(String(160))                 # urban local body / city corporation
    body_code: Mapped[str | None] = mapped_column(String(32))      # LGD ULB code where the source has it
    zone: Mapped[str | None] = mapped_column(String(80))
    district: Mapped[str] = mapped_column(String(80))
    district_code: Mapped[str | None] = mapped_column(String(16))  # LGD district code
    state: Mapped[str] = mapped_column(String(80))
    state_code: Mapped[str | None] = mapped_column(String(8))      # LGD state code
    lgd_code: Mapped[str | None] = mapped_column(String(16))       # LGD ward code, when known
    priority: Mapped[int] = mapped_column(Integer, default=0)      # city layers beat the all-India layer
    current: Mapped[bool] = mapped_column(Boolean, default=True)
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False, deferred=True)


class Agency(Base):
    """An authority, city corporation or utility (reference/directory/agencies.csv)."""

    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)        # IN-29, ULB-802345, GBA-5, BWSSB
    name: Mapped[str] = mapped_column(String(160))
    # state | district | authority | city_corporation | municipality | utility
    kind: Mapped[str] = mapped_column(String(24))
    parent_code: Mapped[str | None] = mapped_column(String(64))
    state_code: Mapped[str | None] = mapped_column(String(4), index=True)
    website: Mapped[str | None] = mapped_column(String(255))
    helpline: Mapped[str | None] = mapped_column(String(32))
    source_url: Mapped[str | None] = mapped_column(String(512))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Office(Base):
    """corporation -> zone -> ward office (generated from the ward layer) or an agency-level office."""

    __tablename__ = "offices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(120), unique=True)       # ULB-802345/W/12, GBA-5/Z/kengeri, IN-29
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    # ward | zone | corporation | municipality | agency | district | state
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(160))
    names: Mapped[dict | None] = mapped_column(JSON)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class OfficeWard(Base):
    """Jurisdiction. Keyed by the ward's stable key (`dataset:external_id`), not its row id, so a reloaded
    boundary version keeps the same offices."""

    __tablename__ = "office_wards"

    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), primary_key=True)
    ward_key: Mapped[str] = mapped_column(String(100), primary_key=True, index=True)


class Position(Base):
    """A post (e.g. the ward's Assistant Engineer) and its current contact. Mail goes to the post, so a
    transfer changes one contact row, not the routing. Only `verified` contacts are ever mailed."""

    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(120), unique=True)       # GBA-5/W/21/ae_works
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(40))
    rank: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # order within an office
    department: Mapped[str] = mapped_column(String(24), index=True)   # roads | swm | swd | electrical | ...
    title: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    holder_name: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(160))
    phone: Mapped[str | None] = mapped_column(String(20))
    contact_status: Mapped[str] = mapped_column(String(12), default="unverified")  # verified | unverified | demo
    source_url: Mapped[str | None] = mapped_column(String(512))
    verified_at: Mapped[date | None] = mapped_column(Date)
    verified_by: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())

    office: Mapped[Office] = relationship(lazy="joined")


class RoutingRule(Base):
    """Complaint category -> department (and agency, when not the ward's corporation), per region."""

    __tablename__ = "routing_rules"
    __table_args__ = (UniqueConstraint("scope", "category_id", name="uq_routing_scope_category"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # most specific wins: an agency (GBA-5, BWSSB), its parent (GBA), a state (IN-29), then * (all of India)
    scope: Mapped[str] = mapped_column(String(64))
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"))
    department: Mapped[str] = mapped_column(String(24))
    agency_code: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(255))


class DirectoryImport(Base):
    """Audit trail: every structure sync and every admin upload (who, which file, what changed)."""

    __tablename__ = "directory_imports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(16), default="sync")       # sync | contacts | routing
    mode: Mapped[str | None] = mapped_column(String(16))                # structure | update | replace
    actor: Mapped[str] = mapped_column(String(80), default="system")    # admin nickname for uploads
    filename: Mapped[str | None] = mapped_column(String(200))
    content: Mapped[str | None] = mapped_column(Text)                   # the uploaded file, for audit / rollback
    files: Mapped[dict] = mapped_column(JSON)
    report: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str | None] = mapped_column(String(64))         # sync inputs (see directory.fingerprint)


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        Index("ix_issues_geo", "category_id", "lat", "lng"),
        Index("ix_issues_status_created", "status", "created_at"),
        Index("ix_issues_region_state", "region_state", "status"),
        Index("ix_issues_region_district", "region_district", "status"),
        Index("ix_issues_region_body", "region_body", "status"),
        # keyset pagination of the complaint feed (see aasha_common.pagination)
        Index("ix_issues_feed_recent", "status", "last_reported_at", "id"),
        Index("ix_issues_feed_reporters", "status", "reporters_count", "last_reported_at", "id"),
        Index("ix_issues_lat_lng", "lat", "lng"),  # map viewport (/api/issues/map)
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
    # Ward at the time of reporting; kept when ward maps are redrawn (see boundaries.load).
    ward_id: Mapped[int | None] = mapped_column(ForeignKey("wards.id"), index=True)
    # Directory codes of the state / district / city the issue is in (app/regions.py), for region pages
    region_state: Mapped[str | None] = mapped_column(String(4))
    region_district: Mapped[str | None] = mapped_column(String(64))
    region_body: Mapped[str | None] = mapped_column(String(64))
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
    ward: Mapped[Ward | None] = relationship(lazy="joined")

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
    __table_args__ = (Index("ix_issue_events_issue_time", "issue_id", "created_at", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_nick: Mapped[str | None] = mapped_column(String(32))
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboundMail(Base):
    """Transactional outbox for mail. A digest is rendered once and stored here, so retries resend exactly the
    same message; `idempotency_key` (kind:period:post) makes re-running a schedule harmless."""
    __tablename__ = "outbound_mails"
    __table_args__ = (Index("ix_outbound_mails_due", "status", "next_attempt_at"),
                      Index("ix_outbound_mails_created", "created_at", "id"))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(24))                  # digest_daily | digest_monthly
    period: Mapped[str] = mapped_column(String(10))                # 2026-12-12 | 2026-11
    position_code: Mapped[str | None] = mapped_column(String(120), index=True)
    to_email: Mapped[str] = mapped_column(String(254))
    contact_status: Mapped[str] = mapped_column(String(12))        # verified | demo (never unverified)
    subject: Mapped[str] = mapped_column(String(300))
    html: Mapped[str] = mapped_column(Text)
    text_body: Mapped[str] = mapped_column(Text)
    attachments: Mapped[list] = mapped_column(JSON, default=list)  # [{filename, content_type, content}] (text)
    inline_images: Mapped[list] = mapped_column(JSON, default=list)  # [{cid, url}] resolved from storage at send
    issue_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | sent | failed | cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
    transport: Mapped[str | None] = mapped_column(String(12))
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DigestRun(Base):
    """One build of the daily or monthly digest. Unique per (kind, period, run): the scheduler builds each
    period once no matter how many workers run; an admin re-send is a new run number."""
    __tablename__ = "digest_runs"
    __table_args__ = (UniqueConstraint("kind", "period", "run", name="uq_digest_runs_kind_period_run"),)

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))
    period: Mapped[str] = mapped_column(String(10))
    run: Mapped[int] = mapped_column(Integer, default=1)
    actor: Mapped[str] = mapped_column(String(80), default="scheduler")
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    mails: Mapped[int] = mapped_column(Integer, default=0)
    issues: Mapped[int] = mapped_column(Integer, default=0)
    held: Mapped[dict] = mapped_column(JSON, default=dict)   # complaints with no deliverable recipient, by reason


class OutboxEvent(Base):
    """Transactional outbox: domain events written in the same transaction as the change they describe, then
    relayed to other services (at least once; consumers dedupe by id). Never edited except delivery bookkeeping."""
    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_events_pending", "published_at", "seq"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), unique=True)   # delivery order
    type: Mapped[str] = mapped_column(String(48))                 # report.created | issue.resolved | ...
    aggregate_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)   # the issue
    payload: Mapped[dict] = mapped_column(JSON)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
