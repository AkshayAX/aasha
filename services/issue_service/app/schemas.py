import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["open", "resolved", "withdrawn"]
VoteValue = Literal["resolved", "unresolved"]
Severity = Literal["low", "medium", "high"]


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name_en: str
    names: dict[str, str]
    spoken: dict[str, str] | None = None
    icon: str
    department: str
    dedup_radius_m: int
    dedup_window_days: int
    deletion_window_hours: int
    keywords: list[str]


class AreaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    names: dict[str, str] | None = None
    city: str
    district: str
    state: str
    lat: float
    lng: float


class WardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: str
    name: str
    names: dict[str, str] | None = None
    body: str
    zone: str | None = None
    district: str
    state: str
    lgd_code: str | None = None


class WardDetailOut(WardOut):
    current: bool
    open: int
    resolved: int
    open_high_severity: int
    median_days_to_resolve: float | None
    oldest_open_days: int | None
    boundary_source: str


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    category_id: str
    category_name: str
    category_icon: str
    title: str
    titles: dict[str, str] = {}
    description: str
    severity: str
    lat: float
    lng: float
    address: str | None
    area: AreaOut | None
    ward: WardOut | None = None
    photo_url: str | None
    status: str
    reporters_count: int
    resolved_votes: int
    unresolved_votes: int
    reopened_count: int
    created_by_nick: str
    created_at: datetime
    last_reported_at: datetime
    resolved_at: datetime | None
    distance_m: float | None = None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_nick: str
    description: str
    language: str
    source: str
    photo_url: str | None
    created_at: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    type: str
    user_nick: str | None
    meta: dict | None
    created_at: datetime


class MyParticipation(BaseModel):
    report_id: uuid.UUID
    reported_at: datetime
    can_withdraw_until: datetime
    can_withdraw: bool
    my_vote: VoteValue | None
    my_vote_at: datetime | None


class RegionRef(BaseModel):
    code: str
    level: str
    name: str


class IssueDetailOut(IssueOut):
    # newest TIMELINE_PAGE events in time order; older ones via GET /api/issues/{id}/events?cursor=...
    timeline: list[EventOut]
    timeline_total: int
    timeline_next_cursor: str | None = None
    me: MyParticipation | None = None
    regions: list[RegionRef] = []   # India > state > district > city > ward, for links to region pages


class ReportCreate(BaseModel):
    category_id: str
    title: str = Field(min_length=3, max_length=160)
    title_local: str | None = Field(default=None, max_length=160)  # same title in `language`
    description: str = Field(default="", max_length=4000)
    severity: Severity = "medium"
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    photo_url: str | None = Field(default=None, max_length=512)
    transcript: str | None = Field(default=None, max_length=4000)
    language: str = Field(default="en", max_length=8)
    source: Literal["voice", "form"] = "voice"


class ReportCreatedOut(BaseModel):
    merged: bool  # True when attached to an existing issue
    reopened: bool
    already_reported: bool
    issue: IssueOut
    report_id: uuid.UUID


class IssuePatch(BaseModel):
    """Only the original reporter, only within the category's deletion window, only while sole reporter."""
    title: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    category_id: str | None = None
    severity: Severity | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    photo_url: str | None = None


class VoteIn(BaseModel):
    vote: VoteValue


class VoteOut(BaseModel):
    issue: IssueOut
    status_changed: bool


class Page(BaseModel):
    """Cursor page: pass next_cursor back as ?cursor= for the next page; null on the last one."""
    items: list[IssueOut]
    next_cursor: str | None = None
    total: int | None = None  # only with ?include_total=true


class EventPage(BaseModel):
    items: list[EventOut]  # newest first
    next_cursor: str | None = None


class GeocodeOut(BaseModel):
    area: AreaOut | None
    address: str | None
    ward: WardOut | None = None


class ResponsibleStep(BaseModel):
    level: int                 # 1 ward, 2 zone, 3 corporation / agency
    office: str
    office_kind: str
    title: str
    department: str
    holder_name: str | None    # only for verified (or clearly demo) contacts
    contact_status: str        # verified | unverified | demo
    verified_at: date | None
    source_url: str | None
    recipient: bool            # the post Aasha's mail goes to


class ResponsibleOut(BaseModel):
    status: str                # routed | needs_contact | no_directory | no_ward
    department: str | None
    agency: str | None
    agency_helpline: str | None
    note: str | None
    chain: list[ResponsibleStep]
