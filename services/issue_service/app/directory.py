"""Responsible-office directory: sync from reference files + resolve who is responsible for an issue.

* Structure (offices and the wards they cover) is GENERATED from the loaded GBA ward layer; posts come from
  `position_templates.csv`; agencies and default routing from reference files (`sync`).
* Contacts and routing are DATA owned by admins: the database is the source of truth, changed only through a
  validated upload (CSV) with a dry-run preview and an audit record (`plan_upload` / `apply_upload`).
* In demo mode, posts nobody has filled in get a generated placeholder (fictional name, demo email).
Nothing is ever mailed to a contact that is not verified.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Agency, Category, DirectoryImport, Issue, Office, OfficeWard, Position, RoutingRule

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "reference" / "directory"
WARD_DATASET = "gba_wards_2025"          # the layer offices are generated from
OFFICE_LEVEL = {"ward": 1, "zone": 2, "corporation": 3, "agency": 3}
STATUSES = {"verified", "unverified", "demo"}
DEPARTMENTS = {"roads", "swm", "swd", "electrical", "forest", "animal_husbandry", "water", "general"}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_PHONE = re.compile(r"^\+?[0-9][0-9 -]{5,18}$")


class DirectoryError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__(f"{len(errors)} problem(s) in the directory files:\n  " + "\n  ".join(errors[:50]))
        self.errors = errors


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def ward_office_code(body_code: str, number: str) -> str:
    return f"{body_code}/W/{number}"


def zone_office_code(body_code: str, zone: str) -> str:
    return f"{body_code}/Z/{slug(zone)}"


# --------------------------------------------------------------------------- reading + validation
def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def validate_contact(row: dict[str, str], line: int, known_positions: set[str], today: date,
                     demo_email: str | None = None) -> list[str]:
    where = f"line {line} ({row.get('position_code') or '?'})"
    errs: list[str] = []
    status, email, phone = row.get("status", ""), row.get("email", ""), row.get("phone", "")
    if row.get("position_code") not in known_positions:
        errs.append(f"{where}: unknown position_code")
    if status not in STATUSES:
        errs.append(f"{where}: status must be one of {sorted(STATUSES)}")
    if email and not _EMAIL.match(email):
        errs.append(f"{where}: invalid email")
    if phone and not _PHONE.match(phone):
        errs.append(f"{where}: invalid phone")
    if status == "demo" and email and not (email.endswith(".invalid") or (demo_email and email == demo_email)):
        errs.append(f"{where}: demo contacts must use a .invalid email or the configured DIRECTORY_DEMO_EMAIL")
    if status == "verified":
        if email.endswith(".invalid"):
            errs.append(f"{where}: a verified contact can't use a .invalid email")
        if not (email or phone):
            errs.append(f"{where}: verified contact needs an email or phone")
        if not row.get("source_url", "").startswith(("http://", "https://")):
            errs.append(f"{where}: verified contact needs a source_url")
        if not row.get("verified_by"):
            errs.append(f"{where}: verified contact needs verified_by")
        try:
            when = date.fromisoformat(row.get("verified_at", ""))
            if when > today:
                errs.append(f"{where}: verified_at is in the future")
        except ValueError:
            errs.append(f"{where}: verified_at must be a YYYY-MM-DD date")
    return errs


# --------------------------------------------------------------------------- sync
@dataclass
class SyncResult:
    files: dict[str, str] = field(default_factory=dict)
    counts: Counter = field(default_factory=Counter)

    def report(self) -> dict[str, Any]:
        return {"files": self.files, **dict(self.counts)}


async def _upsert(session: AsyncSession, model, code: str, **values) -> Any:
    obj = await session.scalar(select(model).where(model.code == code))
    if obj is None:
        obj = model(code=code, **values)
        session.add(obj)
    else:
        for k, v in values.items():
            setattr(obj, k, v)
    await session.flush()
    return obj


async def sync(session: AsyncSession, *, reference_dir: Path = REFERENCE_DIR, demo_email: str | None = None,
               include_demo: bool = False) -> dict[str, Any]:
    """Rebuild offices from the ward layer and apply templates / agencies / default routing. One transaction:
    any validation error aborts the whole sync. Posts that disappear are deactivated, never deleted.
    Contacts are never touched here (admins own them), except generating placeholders in demo mode."""
    res = SyncResult()
    for name in ("agencies.csv", "position_templates.csv", "routing.csv"):
        res.files[name] = hashlib.sha256((reference_dir / name).read_bytes()).hexdigest()[:16]

    # agencies
    agencies: dict[str, Agency] = {}
    for row in _read(reference_dir / "agencies.csv"):
        agencies[row["code"]] = await _upsert(
            session, Agency, row["code"], name=row["name"], kind=row["kind"], parent_code=row["parent_code"] or None,
            website=row["website"] or None, helpline=row["helpline"] or None, source_url=row["source_url"] or None,
            active=True)
    res.counts["agencies"] = len(agencies)

    templates: dict[str, list[dict[str, str]]] = {}
    errors: list[str] = []
    for i, row in enumerate(_read(reference_dir / "position_templates.csv"), start=2):
        if row["department"] not in DEPARTMENTS:
            errors.append(f"position_templates line {i}: unknown department {row['department']!r}")
        templates.setdefault(row["office_kind"], []).append(row)

    # offices generated from the current ward layer: corporation -> zone -> ward
    wards = (await session.execute(text("""
        SELECT w.external_id, w.number, w.name, w.names, w.body_code, w.zone
        FROM wards w JOIN boundary_datasets d ON d.id = w.dataset_id
        WHERE d.key = :k AND w.current"""), {"k": WARD_DATASET})).all()
    seen_offices: set[str] = set()
    seen_positions: set[str] = set()
    office_wards: dict[str, set[str]] = {}

    async def office(code: str, agency_code: str, kind: str, name: str, parent: Office | None,
                     names: dict | None = None) -> Office | None:
        agency = agencies.get(agency_code)
        if agency is None:
            errors.append(f"ward layer: no agency {agency_code!r} in agencies.csv")
            return None
        if code not in seen_offices:
            seen_offices.add(code)
            o = await _upsert(session, Office, code, agency_id=agency.id, kind=kind, name=name, names=names,
                              parent_id=parent.id if parent else None, active=True)
            for t in templates.get(kind, []):
                pcode = f"{code}/{t['role']}"
                seen_positions.add(pcode)
                await _upsert(session, Position, pcode, office_id=o.id, role=t["role"], department=t["department"],
                              title=t["title"], active=True)
            return o
        return await session.scalar(select(Office).where(Office.code == code))

    for ext_id, number, wname, wnames, body_code, zone in wards:
        wnames = json.loads(wnames) if isinstance(wnames, str) else wnames
        ward_key = f"{WARD_DATASET}:{ext_id}"
        corp = await office(body_code, body_code, "corporation", agencies[body_code].name
                            if body_code in agencies else body_code, None)
        if corp is None:
            continue
        zone_o = await office(zone_office_code(body_code, zone or "unzoned"), body_code, "zone",
                              f"{zone} Zone" if zone else "Zone not set", corp)
        ward_o = await office(ward_office_code(body_code, number), body_code, "ward",
                              f"Ward {number} {wname} office", zone_o,
                              {"kn": f"ವಾರ್ಡ್ {number} {wnames['kn']} ಕಚೇರಿ"} if (wnames or {}).get("kn") else None)
        for o in (corp, zone_o, ward_o):
            office_wards.setdefault(o.code, set()).add(ward_key)

    # agency-level offices (utilities such as BWSSB): one office, city-wide
    for code, agency in agencies.items():
        if agency.kind == "utility":
            await office(code, code, "agency", agency.name, None)

    # jurisdiction: replace the ward sets of generated offices
    for code, keys in office_wards.items():
        o = await session.scalar(select(Office).where(Office.code == code))
        await session.execute(text("DELETE FROM office_wards WHERE office_id = :o"), {"o": o.id})
        session.add_all(OfficeWard(office_id=o.id, ward_key=k) for k in keys)
    res.counts["offices"] = len(seen_offices)
    res.counts["wards_covered"] = len({k for keys in office_wards.values() for k in keys})

    # deactivate what is no longer generated (kept for history and old routing explanations)
    res.counts["offices_deactivated"] = (await session.execute(
        update(Office).where(Office.code.not_in(seen_offices), Office.active).values(active=False))).rowcount or 0
    stale_posts = update(Position).where(Position.code.not_in(seen_positions), Position.active).values(active=False)
    res.counts["positions_deactivated"] = (await session.execute(stale_posts)).rowcount or 0
    res.counts["positions"] = len(seen_positions)

    # routing rules
    categories = set((await session.scalars(select(Category.id))).all())
    for i, row in enumerate(_read(reference_dir / "routing.csv"), start=2):
        if row["category_id"] not in categories:
            errors.append(f"routing line {i}: unknown category {row['category_id']!r}")
            continue
        if row["department"] not in DEPARTMENTS:
            errors.append(f"routing line {i}: unknown department {row['department']!r}")
        if row["agency_code"] and row["agency_code"] not in agencies:
            errors.append(f"routing line {i}: unknown agency {row['agency_code']!r}")
        exists = await session.scalar(select(RoutingRule.id).where(
            RoutingRule.scope == row["scope"], RoutingRule.category_id == row["category_id"]))
        if exists is None:  # the file holds defaults; once set, routing is changed by an admin upload
            session.add(RoutingRule(scope=row["scope"], category_id=row["category_id"], department=row["department"],
                                    agency_code=row["agency_code"] or None, note=row["note"] or None))
            res.counts["routing_rules_added"] += 1

    if include_demo:
        res.counts["placeholders"] = await fill_placeholders(session, demo_email)

    if errors:
        await session.rollback()
        raise DirectoryError(errors)
    report = res.report()
    session.add(DirectoryImport(kind="sync", mode="structure", actor="system", files=res.files, report=report))
    await session.commit()
    return report


# --------------------------------------------------------------------------- placeholders (demo mode)
PLACEHOLDER_NOTE = "Generated placeholder (fictional person)"
_FIRST = ["Anitha", "Basavaraj", "Chaitra", "Deepak", "Girish", "Harini", "Kavitha", "Lokesh", "Manjunath", "Nandini",
          "Prakash", "Ramesh", "Shruthi", "Suresh", "Usha", "Vinay", "Yashoda", "Rekha", "Mahesh", "Pallavi"]
_LAST = ["Gowda", "Hegde", "Kulkarni", "Murthy", "Naik", "Patil", "Rao", "Shetty", "Reddy", "Bhat", "Kumar", "Prasad"]


def placeholder_name(code: str) -> str:
    """Deterministic fictional name per post, so placeholders don't change on every sync."""
    h = int(hashlib.sha256(code.encode()).hexdigest(), 16)
    return f"{_FIRST[h % len(_FIRST)]} {_LAST[(h // len(_FIRST)) % len(_LAST)]}"


def placeholder_email(code: str, demo_email: str | None) -> str:
    return demo_email or f"{slug(code.replace('/', '.'))}@demo.aasha.invalid"


async def fill_placeholders(session: AsyncSession, demo_email: str | None) -> int:
    """Give every post with no contact (or an older placeholder) a fictional holder and the demo email.
    Real contacts set by an admin upload are never overwritten."""
    posts = await session.scalars(select(Position).where(
        Position.active,
        ((Position.contact_status == "unverified") & Position.holder_name.is_(None) & Position.email.is_(None))
        | ((Position.contact_status == "demo") & (Position.notes == PLACEHOLDER_NOTE))))
    n = 0
    for p in posts:
        name, email = placeholder_name(p.code), placeholder_email(p.code, demo_email)
        if (p.holder_name, p.email, p.contact_status) != (name, email, "demo"):
            p.holder_name, p.email, p.phone, p.contact_status, p.notes = name, email, None, "demo", PLACEHOLDER_NOTE
            p.source_url = p.verified_at = p.verified_by = None
            n += 1
    return n


# --------------------------------------------------------------------------- admin uploads (CSV)
@dataclass(frozen=True)
class FieldSpec:
    name: str
    required: bool
    description: str
    allowed: tuple[str, ...] = ()
    example: str = ""


FILE_SPECS: dict[str, dict[str, Any]] = {
    "contacts": {
        "title": "Officer contacts",
        "description": "One row per post. Upload the full file to replace every contact, or only the rows that "
                       "changed to update those posts. Download the current contacts, edit them in a "
                       "spreadsheet, save as CSV (UTF-8) and upload. Extra columns such as office and title in "
                       "the export are ignored.",
        "key": "position_code",
        "fields": [
            FieldSpec("position_code", True, "The post, as listed in the export (office code / role).",
                      example="GBA-5/W/21/ae_works"),
            FieldSpec("holder_name", False, "Officer's name as officially published.", example="R. Example"),
            FieldSpec("email", False, "Official email of the post. Required to receive mail.",
                      example="ae.ward21@example.gov.in"),
            FieldSpec("phone", False, "Official phone, digits with optional +, spaces or dashes.",
                      example="080-22975500"),
            FieldSpec("status", True, "verified = checked against an official source; mail is sent only to "
                      "verified contacts. unverified = not checked. demo = fictional, for testing.",
                      allowed=("verified", "unverified", "demo"), example="verified"),
            FieldSpec("source_url", False, "Where the contact was confirmed (required when verified).",
                      example="https://bengaluruwest.karnataka.gov.in/contacts"),
            FieldSpec("verified_at", False, "Date it was confirmed, YYYY-MM-DD (required when verified).",
                      example="2026-12-10"),
            FieldSpec("verified_by", False, "Who confirmed it (required when verified).", example="admin:kavya"),
            FieldSpec("notes", False, "Anything reviewers should know.", example="Confirmed by phone with zone office"),
        ],
    },
    "routing": {
        "title": "Complaint routing",
        "description": "Which department (and agency, when it is not the ward's corporation) handles each "
                       "complaint category in a region. Rows listed replace the rule for that scope and category.",
        "key": "scope,category_id",
        "fields": [
            FieldSpec("scope", True, "Agency code the rule applies to, e.g. GBA for all Bengaluru corporations.",
                      example="GBA"),
            FieldSpec("category_id", True, "Complaint category id.", example="garbage"),
            FieldSpec("department", True, "Department whose posts handle it.", allowed=tuple(sorted(DEPARTMENTS)),
                      example="swm"),
            FieldSpec("agency_code", False, "Another agency that handles it instead (e.g. BWSSB for water).",
                      example=""),
            FieldSpec("note", False, "Explanation shown with the routing.", example=""),
        ],
    },
}
MAX_UPLOAD_BYTES = 2 * 1024 * 1024


def spec_out(kind: str) -> dict[str, Any]:
    spec = FILE_SPECS[kind]
    return {"kind": kind, "title": spec["title"], "description": spec["description"], "key": spec["key"],
            "fields": [f.__dict__ | {"allowed": list(f.allowed)} for f in spec["fields"]],
            "template": template_csv(kind)}


def template_csv(kind: str) -> str:
    fields = FILE_SPECS[kind]["fields"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f.name for f in fields])
    w.writerow([f.example for f in fields])
    return out.getvalue()


def parse_upload(kind: str, content: bytes) -> tuple[list[tuple[int, dict[str, str]]], list[str]]:
    """CSV bytes -> (line number, row) pairs. Accepts Excel's UTF-8 BOM; rejects missing required columns."""
    if len(content) > MAX_UPLOAD_BYTES:
        return [], [f"file is larger than {MAX_UPLOAD_BYTES // 1024} KB"]
    try:
        text_ = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], ["file must be saved as CSV UTF-8"]
    reader = csv.DictReader(io.StringIO(text_))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [f.name for f in FILE_SPECS[kind]["fields"] if f.required and f.name not in header]
    if missing:
        return [], [f"missing required column(s): {', '.join(missing)} (found: {', '.join(header) or 'nothing'})"]
    names = {f.name for f in FILE_SPECS[kind]["fields"]}
    rows = []
    for i, raw in enumerate(reader, start=2):
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k and k.strip() in names}
        if any(row.values()):
            rows.append((i, {f: row.get(f, "") for f in names}))
    if not rows:
        return [], ["the file has no data rows"]
    return rows, []


_CONTACT_COLS = ("holder_name", "email", "phone", "contact_status", "source_url", "verified_at", "verified_by",
                 "notes")


def _contact_values(row: dict[str, str]) -> dict[str, Any]:
    return {"holder_name": row["holder_name"] or None, "email": row["email"] or None, "phone": row["phone"] or None,
            "contact_status": row["status"], "source_url": row["source_url"] or None,
            "verified_at": date.fromisoformat(row["verified_at"]) if row["verified_at"] else None,
            "verified_by": row["verified_by"] or None, "notes": row["notes"] or None}


async def plan_upload(session: AsyncSession, kind: str, content: bytes, *, mode: str = "update",
                      demo_email: str | None = None, today: date | None = None) -> dict[str, Any]:
    """Validate an upload and compute what it would change. Nothing is written."""
    plan = await _plan(session, kind, content, mode=mode, demo_email=demo_email, today=today or date.today())
    plan.pop("_apply", None)
    return plan


async def apply_upload(session: AsyncSession, kind: str, content: bytes, *, mode: str = "update", actor: str,
                       filename: str, demo_email: str | None = None, demo: bool = False,
                       today: date | None = None) -> dict[str, Any]:
    """Validate and apply in one transaction, with an audit record holding the uploaded file itself."""
    plan = await _plan(session, kind, content, mode=mode, demo_email=demo_email, today=today or date.today())
    apply = plan.pop("_apply", None)
    if plan["errors"]:
        return plan
    await apply()
    if kind == "contacts" and demo:
        plan["summary"]["placeholders"] = await fill_placeholders(session, demo_email)
    session.add(DirectoryImport(
        kind=kind, mode=mode, actor=actor, filename=filename[:200], content=content.decode("utf-8-sig"),
        files={filename[:200]: hashlib.sha256(content).hexdigest()[:16]}, report=plan["summary"]))
    await session.commit()
    plan["applied"] = True
    return plan


async def _plan(session: AsyncSession, kind: str, content: bytes, *, mode: str, demo_email: str | None,
                today: date) -> dict[str, Any]:
    if kind not in FILE_SPECS:
        return {"errors": [f"unknown file kind {kind!r}"], "summary": {}, "changes": []}
    if mode not in {"update", "replace"} or (kind == "routing" and mode == "replace"):
        return {"errors": [f"mode {mode!r} is not supported for {kind}"], "summary": {}, "changes": []}
    rows, errors = parse_upload(kind, content)
    if errors:
        return {"errors": errors, "summary": {}, "changes": [], "applied": False}
    return await (_plan_contacts if kind == "contacts" else _plan_routing)(
        session, rows, mode=mode, demo_email=demo_email, today=today)


async def _plan_contacts(session, rows, *, mode, demo_email, today) -> dict[str, Any]:
    posts = {p.code: p for p in await session.scalars(select(Position).where(Position.active))}
    errors: list[str] = []
    seen: dict[str, int] = {}
    changes: list[dict[str, Any]] = []
    summary: Counter = Counter()
    for line, row in rows:
        code = row["position_code"]
        if code in seen:
            errors.append(f"line {line} ({code}): duplicate of line {seen[code]}")
            continue
        seen[code] = line
        row_errors = validate_contact(row, line, set(posts), today, demo_email)
        if row_errors:
            errors.extend(row_errors)
            continue
        new, p = _contact_values(row), posts[code]
        diff = {c: [getattr(p, c), v] for c, v in new.items() if getattr(p, c) != v}
        if diff:
            summary["updated"] += 1
            changes.append({"key": code, "title": p.title, "office": p.office.name,
                            "fields": {k: [str(a) if a is not None else None, str(b) if b is not None else None]
                                       for k, (a, b) in diff.items()}})
        else:
            summary["unchanged"] += 1
        summary[f"status_{row['status']}"] += 1
    resets = [c for c, p in posts.items() if c not in seen and (p.holder_name or p.email or p.phone)] \
        if mode == "replace" else []
    summary["cleared"] = len(resets)

    async def apply() -> None:
        for _, row in rows:
            p = posts[row["position_code"]]
            for k, v in _contact_values(row).items():
                setattr(p, k, v)
        for code in resets:
            p = posts[code]
            for k in _CONTACT_COLS:
                setattr(p, k, "unverified" if k == "contact_status" else None)

    return {"errors": errors, "summary": dict(summary), "changes": changes[:100], "applied": False,
            "_apply": apply}


async def _plan_routing(session, rows, *, mode, demo_email, today) -> dict[str, Any]:
    categories = set((await session.scalars(select(Category.id))).all())
    agencies = set((await session.scalars(select(Agency.code))).all())
    current = {(r.scope, r.category_id): r for r in await session.scalars(select(RoutingRule))}
    errors: list[str] = []
    changes: list[dict[str, Any]] = []
    summary: Counter = Counter()
    for line, row in rows:
        where = f"line {line} ({row['scope']}/{row['category_id']})"
        if row["category_id"] not in categories:
            errors.append(f"{where}: unknown category")
        if row["department"] not in DEPARTMENTS:
            errors.append(f"{where}: department must be one of {sorted(DEPARTMENTS)}")
        if row["scope"] not in agencies:
            errors.append(f"{where}: unknown scope agency")
        if row["agency_code"] and row["agency_code"] not in agencies:
            errors.append(f"{where}: unknown agency_code")
        old = current.get((row["scope"], row["category_id"]))
        new = {"department": row["department"], "agency_code": row["agency_code"] or None, "note": row["note"] or None}
        diff = {k: [getattr(old, k) if old else None, v] for k, v in new.items() if not old or getattr(old, k) != v}
        summary["added" if old is None else "updated" if diff else "unchanged"] += 1
        if diff:
            changes.append({"key": f"{row['scope']}/{row['category_id']}", "fields": diff})

    async def apply() -> None:
        for _, row in rows:
            rule = current.get((row["scope"], row["category_id"])) or RoutingRule(
                scope=row["scope"], category_id=row["category_id"])
            rule.department, rule.agency_code = row["department"], row["agency_code"] or None
            rule.note = row["note"] or None
            session.add(rule)

    return {"errors": errors, "summary": dict(summary), "changes": changes[:100], "applied": False,
            "_apply": apply}


async def export_csv(session: AsyncSession, kind: str) -> str:
    """Current data in the upload format (plus read-only helper columns), for edit-and-re-upload."""
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "contacts":
        w.writerow(["position_code", "office", "title", "department", "holder_name", "email", "phone", "status",
                    "source_url", "verified_at", "verified_by", "notes"])
        posts = await session.scalars(select(Position).where(Position.active).order_by(Position.code))
        for p in posts:
            w.writerow([p.code, p.office.name, p.title, p.department, p.holder_name or "", p.email or "",
                        p.phone or "", p.contact_status, p.source_url or "",
                        p.verified_at.isoformat() if p.verified_at else "", p.verified_by or "", p.notes or ""])
    else:
        w.writerow([f.name for f in FILE_SPECS["routing"]["fields"]])
        for r in await session.scalars(select(RoutingRule).order_by(RoutingRule.scope, RoutingRule.category_id)):
            w.writerow([r.scope, r.category_id, r.department, r.agency_code or "", r.note or ""])
    return out.getvalue()


# --------------------------------------------------------------------------- resolution
@dataclass
class Step:
    level: int
    office: Office
    position: Position

    @property
    def deliverable(self) -> bool:
        """Real mail goes only to verified contacts with an email."""
        return self.position.contact_status == "verified" and bool(self.position.email)

    @property
    def demo_deliverable(self) -> bool:
        return self.position.contact_status == "demo" and bool(self.position.email)


@dataclass
class Responsibility:
    status: str                      # routed | needs_contact | no_directory | no_ward
    department: str | None = None
    agency: Agency | None = None
    chain: list[Step] = field(default_factory=list)
    note: str | None = None

    def recipient(self, *, allow_demo: bool = False) -> Step | None:
        return next((s for s in self.chain if s.deliverable or (allow_demo and s.demo_deliverable)), None)


async def responsible_for(session: AsyncSession, issue: Issue) -> Responsibility:
    """Ordered chain of posts for this issue's ward and category: ward -> zone -> corporation (department posts
    before the general one at each level). The first post with a verified email is the recipient."""
    if issue.ward is None:
        return Responsibility(status="no_ward")
    ward_key = f"{WARD_DATASET}:{issue.ward.external_id}"
    corp = await session.scalar(select(Agency).where(Agency.code == issue.ward.body_code))
    if corp is None:
        return Responsibility(status="no_directory")
    rule = await session.scalar(select(RoutingRule).where(
        RoutingRule.category_id == issue.category_id,
        RoutingRule.scope.in_([corp.code, corp.parent_code or corp.code])))
    if rule is None:
        return Responsibility(status="no_directory", agency=corp)

    if rule.agency_code:  # a utility, not the corporation
        agency = await session.scalar(select(Agency).where(Agency.code == rule.agency_code))
        offices = list(await session.scalars(select(Office).where(Office.agency_id == agency.id, Office.active)))
    else:
        agency = corp
        offices = list(await session.scalars(
            select(Office).join(OfficeWard, OfficeWard.office_id == Office.id)
            .where(OfficeWard.ward_key == ward_key, Office.active)))
    offices.sort(key=lambda o: OFFICE_LEVEL.get(o.kind, 9))
    chain: list[Step] = []
    for o in offices:
        posts = list(await session.scalars(select(Position).where(
            Position.office_id == o.id, Position.active,
            Position.department.in_([rule.department, "general"]))))
        posts.sort(key=lambda p: p.department == "general")  # the department's post first, then the general one
        chain.extend(Step(OFFICE_LEVEL.get(o.kind, 9), o, p) for p in posts)
    result = Responsibility(status="routed", department=rule.department, agency=agency, chain=chain, note=rule.note)
    if result.recipient() is None:
        result.status = "needs_contact"
    return result
