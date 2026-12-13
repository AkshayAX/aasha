"""Responsible-office directory: sync from reference files + resolve who is responsible for an issue.

* National structure, GENERATED: a state office per state, a district office per district, and an office for every
  city / town in the loaded ward layers (corporations also get ward and zone offices); posts come from
  `position_templates.csv`. City-specific agencies (Bengaluru's corporations, BWSSB) are overrides (`sync`).
* Routing is layered: national defaults (`*`), overridden per state (IN-29), city authority (GBA) or body.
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

from .boundaries import LGD_STATES
from .models import Agency, Category, DirectoryImport, Issue, Office, OfficeWard, Position, RoutingRule

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "reference" / "directory"
# Escalation order: ward -> zone -> city / town (or a utility, or the district for rural areas) -> state
OFFICE_LEVEL = {"ward": 1, "zone": 2, "corporation": 3, "municipality": 3, "agency": 3, "district": 3, "state": 4}
NATIONAL = "*"   # routing scope for all of India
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


_STATE_ALIASES = {"nctofdelhi": "7", "delhi": "7", "orissa": "21", "pondicherry": "34", "jammukashmir": "1",
                  "andamannicobar": "35", "dadranagarhaveli": "38", "damananddiu": "38"}


def state_code_for(name: str | None) -> str | None:
    """'Karnataka' / 'NCT of Delhi' / 'TAMIL NADU' -> LGD state code."""
    if not name:
        return None
    key = re.sub(r"[^a-z]", "", name.lower()).replace("and", "")
    for code, canonical in LGD_STATES.items():
        if re.sub(r"[^a-z]", "", canonical.lower()).replace("and", "") == key:
            return code
    return _STATE_ALIASES.get(key)


def state_agency_code(state_code: str) -> str:
    return f"IN-{state_code}"


def district_agency_code(state_code: str, district: str) -> str:
    return f"DIST-{state_code}-{slug(district)[:40]}"


def body_agency_code(body_code: str) -> str:
    return f"ULB-{body_code}"


# "Pune (M Corp.)", "Indore (Imc)", "Greater Hyderabad (Ghmc)", "Nagar Nigam"; but "(Cmc)" / "(Tmc)" are councils
_CORPORATION = re.compile(
    r"corp|mahanagar|nagar\s*nigam|\(\s*(?![ct]mc\b)[a-z]{0,3}\.?\s*m\.?\s*c\.?\s*\)|\bm\.?\s*c\.?$", re.I)
CORPORATION_MIN_WARDS = 50   # source names are inconsistent; big bodies are corporations whatever their name says


def infer_body_kind(name: str, ward_count: int) -> str:
    """corporation | municipality. Inferred from the name and size; body_overrides.csv corrects mistakes."""
    return "corporation" if _CORPORATION.search(name or "") or ward_count >= CORPORATION_MIN_WARDS else "municipality"


_SUFFIXES = {"cmc": "City Municipal Council", "tmc": "Town Municipal Council", "tp": "Town Panchayat",
             "mc": "Municipal Corporation", "mcorp": "Municipal Corporation", "m": "Municipality",
             "np": "Nagar Panchayat", "npp": "Nagar Palika Parishad"}


def _tidy_body_name(name: str) -> str:
    """'Hosapete (Cmc)' -> 'Hosapete City Municipal Council', 'Kalbruagi Mcorp' -> '... Municipal Corporation'."""
    name = re.sub(r"\s+", " ", name or "").strip()
    m = re.match(r"^(.+?)\s*\(\s*([a-z. ]+?)\s*\)$", name, re.I) or re.match(r"^(.+?)\s+(m\s?corp)\.?$", name, re.I)
    if m:
        abbr = re.sub(r"[^a-z]", "", m.group(2).lower())
        suffix = _SUFFIXES.get(abbr) or ("Municipal Corporation" if abbr.endswith("mc") and len(abbr) <= 4 else None)
        if suffix:
            return f"{m.group(1).strip()} {suffix}"
    return name


def _ward_office_name(number: str, name: str | None) -> str:
    """'Ward 21 Kengeri office'; source names that only repeat the number ('Ward 58', '58') are dropped."""
    plain = re.sub(r"^ward\s*(no\.?)?\s*", "", (name or "").strip(), flags=re.I)
    return f"Ward {number} office" if plain in ("", number) else f"Ward {number} {name.strip()} office"


async def _stage(session: AsyncSession, table: str, columns: list[str], rows: list[dict[str, Any]]) -> str:
    """Bulk-load rows into a temporary table shaped like `table` (COPY, the fastest path into Postgres).
    Dropped at commit. Returns its name."""
    stage = f"stage_{table}"
    cols = ", ".join(columns)
    await session.execute(text(f"DROP TABLE IF EXISTS {stage}"))
    await session.execute(text(f"CREATE TEMP TABLE {stage} ON COMMIT DROP AS SELECT {cols} FROM {table} WITH NO DATA"))
    records = [tuple(json.dumps(v, ensure_ascii=False) if isinstance(v, dict | list) else v for v in
                     (r[c] for c in columns)) for r in rows]
    raw = await (await session.connection()).get_raw_connection()
    await raw.driver_connection.copy_records_to_table(stage, records=records, columns=columns)
    return stage


async def _bulk_upsert(session: AsyncSession, model, rows: list[dict[str, Any]], update_cols: list[str]) -> None:
    """Insert or update by `code` from a COPY-loaded staging table in one statement; rows whose values are
    unchanged are not rewritten (no dead tuples or WAL for a no-op resync)."""
    if not rows:
        return
    # raw SQL skips the model's Python-side defaults: apply them as the ORM would on insert
    defaults = {c.name: c.default.arg for c in model.__table__.columns
                if c.name not in rows[0] and c.default is not None and c.default.is_scalar}
    if defaults:
        rows = [defaults | r for r in rows]
    table, columns = model.__tablename__, list(rows[0])
    stage = await _stage(session, table, columns, rows)
    cols = ", ".join(columns)
    changed = " OR ".join(f"{table}.{c}::text IS DISTINCT FROM EXCLUDED.{c}::text" for c in update_cols)
    await session.execute(text(f"""
        INSERT INTO {table} ({cols}) SELECT {cols} FROM {stage}
        ON CONFLICT (code) DO UPDATE SET {", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)}
        WHERE {changed}"""))


# Bump when the generation logic changes, so existing installs regenerate on their next start.
STRUCTURE_VERSION = 1
SYNC_LOCK = 4_711_002          # pg advisory lock: one directory sync at a time
_REFERENCE_FILES = ("agencies.csv", "position_templates.csv", "routing.csv", "body_overrides.csv")


async def fingerprint(session: AsyncSession, *, reference_dir: Path = REFERENCE_DIR, demo_email: str | None = None,
                      include_demo: bool = False) -> str:
    """Hash of everything the generated directory depends on: the generator version, the reference files, the
    current ward datasets, the categories and the demo settings. Equal fingerprint, equal directory."""
    datasets = (await session.execute(text("""
        SELECT key, sha256, states, id FROM boundary_datasets WHERE retired_at IS NULL ORDER BY key, id"""))).all()
    categories = list(await session.scalars(select(Category.id).order_by(Category.id)))
    inputs = {
        "version": STRUCTURE_VERSION,
        "files": {n: hashlib.sha256((reference_dir / n).read_bytes()).hexdigest() for n in _REFERENCE_FILES},
        "datasets": [[d.key, d.sha256, d.states, d.id] for d in datasets],
        "categories": categories,
        "demo": [include_demo, demo_email if include_demo else None],
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


async def sync(session: AsyncSession, *, reference_dir: Path = REFERENCE_DIR, demo_email: str | None = None,
               include_demo: bool = False, if_changed: bool = False) -> dict[str, Any]:
    """Generate the national directory from every loaded ward layer and the reference files, in one transaction:

    * a state agency/office for every state (escalation: Urban Development / Municipal Administration)
    * a district office for every district (rural complaints, which have no ward)
    * every urban local body in the ward layers: corporations get ward offices (and zones where the data has
      them); municipalities and town panchayats get one office covering all their wards
    * explicit agencies (agencies.csv: e.g. Bengaluru's corporations and BWSSB) override generated ones

    Validation errors abort the whole sync. What is no longer generated is deactivated, never deleted. Contacts are
    never touched here (admins own them), except generating placeholders in demo mode.

    With if_changed, nothing is done when the inputs match the last successful sync (see fingerprint): startup
    runs it this way, so a restart doesn't regenerate tens of thousands of rows for nothing."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SYNC_LOCK})
    fp = await fingerprint(session, reference_dir=reference_dir, demo_email=demo_email, include_demo=include_demo)
    if if_changed:
        last = await session.scalar(select(DirectoryImport.fingerprint).where(DirectoryImport.kind == "sync")
                                    .order_by(DirectoryImport.id.desc()).limit(1))
        if last == fp:
            await session.rollback()
            return {"status": "unchanged", "fingerprint": fp[:16]}
    res = SyncResult()
    files = _REFERENCE_FILES
    for name in files:
        res.files[name] = hashlib.sha256((reference_dir / name).read_bytes()).hexdigest()[:16]
    errors: list[str] = []

    templates: dict[str, list[dict[str, str]]] = {}
    for i, row in enumerate(_read(reference_dir / "position_templates.csv"), start=2):
        if row["department"] not in DEPARTMENTS:
            errors.append(f"position_templates line {i}: unknown department {row['department']!r}")
        if row["office_kind"] not in OFFICE_LEVEL:
            errors.append(f"position_templates line {i}: unknown office_kind {row['office_kind']!r}")
        templates.setdefault(row["office_kind"], []).append(row)
    overrides = {r["body_code"]: r for r in _read(reference_dir / "body_overrides.csv")}
    for code, r in overrides.items():
        if r["kind"] and r["kind"] not in ("corporation", "municipality"):
            errors.append(f"body_overrides {code}: kind must be corporation or municipality")

    wards = (await session.execute(text("""
        SELECT d.key, w.external_id, w.number, w.name, w.names, w.body, w.body_code, w.zone, w.district,
               w.state, w.state_code
        FROM wards w JOIN boundary_datasets d ON d.id = w.dataset_id WHERE w.current"""))).all()
    area_districts = (await session.execute(text("SELECT DISTINCT state, district FROM areas"))).all()

    # ---- agencies: states, districts, generated urban local bodies, then the explicit file on top
    agencies: dict[str, dict[str, Any]] = {}

    def agency(code: str, name: str, kind: str, parent: str | None, state_code: str | None, **extra) -> None:
        agencies[code] = {"code": code, "name": name[:160], "kind": kind, "parent_code": parent,
                          "state_code": state_code, "website": extra.get("website"), "helpline": extra.get("helpline"),
                          "source_url": extra.get("source_url"), "active": True}

    states: dict[str, str] = dict(LGD_STATES)   # every state and union territory, with or without ward data
    districts: dict[str, tuple[str, str]] = {}
    for w in wards:
        if w.state_code:
            states[w.state_code] = LGD_STATES.get(w.state_code, w.state)
            if w.district and w.district != "Unknown":
                districts[district_agency_code(w.state_code, w.district)] = (w.state_code, w.district)
    for state, district in area_districts:
        sc = state_code_for(state)
        if sc:
            states.setdefault(sc, LGD_STATES.get(sc, state))
            districts.setdefault(district_agency_code(sc, district), (sc, district))
    for sc, name in states.items():
        agency(state_agency_code(sc), f"Urban Development Department, {name}", "state", None, sc)
    for code, (sc, district) in districts.items():
        agency(code, f"District Administration, {district}", "district", state_agency_code(sc), sc)

    explicit = {r["code"]: r for r in _read(reference_dir / "agencies.csv")}
    bodies: dict[str, dict[str, Any]] = {}
    for w in wards:
        b = bodies.setdefault(w.body_code, {"name": w.body, "state_code": w.state_code, "wards": 0})
        b["wards"] += 1
    for body_code, b in bodies.items():
        if body_code in explicit:
            continue
        o = overrides.get(body_code, {})
        kind = o.get("kind") or infer_body_kind(b["name"], b["wards"])
        agency(body_agency_code(body_code), o.get("name") or _tidy_body_name(b["name"]),
               "city_corporation" if kind == "corporation" else "municipality",
               state_agency_code(b["state_code"]) if b["state_code"] else None, b["state_code"],
               website=o.get("website") or None)
    for code, r in explicit.items():
        agency(code, r["name"], r["kind"], r["parent_code"] or None, r["state_code"] or None,
               website=r["website"] or None, helpline=r["helpline"] or None, source_url=r["source_url"] or None)
    for code, a in agencies.items():
        if a["parent_code"] and a["parent_code"] not in agencies:
            errors.append(f"agency {code}: unknown parent {a['parent_code']!r}")
    if errors:
        await session.rollback()
        raise DirectoryError(errors)

    before_agencies = set((await session.scalars(select(Agency.code).where(Agency.active))).all())
    await _bulk_upsert(session, Agency, list(agencies.values()),
                       ["name", "kind", "parent_code", "state_code", "website", "helpline", "source_url", "active"])
    if stale := before_agencies - agencies.keys():
        await session.execute(update(Agency).where(Agency.code.in_(stale)).values(active=False))
    agency_ids = dict((await session.execute(select(Agency.code, Agency.id))).all())
    res.counts["agencies"] = len(agencies)
    res.counts["states"], res.counts["districts"] = len(states), len(districts)

    # ---- offices and the wards each covers
    offices: dict[str, dict[str, Any]] = {}
    parents: dict[str, str | None] = {}
    office_wards: dict[str, set[str]] = {}

    def office(code: str, agency_code: str, kind: str, name: str, parent: str | None,
               names: dict | None = None) -> str:
        if code not in offices:
            offices[code] = {"code": code, "agency_id": agency_ids[agency_code], "kind": kind, "name": name[:160],
                             "names": names, "active": True}
            parents[code] = parent
        return code

    for sc in states:
        office(state_agency_code(sc), state_agency_code(sc), "state", agencies[state_agency_code(sc)]["name"], None)
    for code, (sc, district) in districts.items():
        office(code, code, "district", f"{district} District office", state_agency_code(sc))
    for code, a in agencies.items():
        if a["kind"] == "utility":
            office(code, code, "agency", a["name"], state_agency_code(a["state_code"]) if a["state_code"] else None)

    for w in wards:
        acode = w.body_code if w.body_code in explicit else body_agency_code(w.body_code)
        kind = "corporation" if agencies[acode]["kind"] == "city_corporation" else "municipality"
        top = office(acode, acode, kind, agencies[acode]["name"],
                     state_agency_code(w.state_code) if w.state_code else None)
        ward_key = f"{w.key}:{w.external_id}"
        covering = [top]
        if kind == "corporation":
            parent = top
            if w.zone:
                parent = office(zone_office_code(acode, w.zone), acode, "zone", f"{w.zone} Zone", top)
                covering.append(parent)
            names = json.loads(w.names) if isinstance(w.names, str) else w.names
            covering.append(office(
                ward_office_code(acode, w.number), acode, "ward", _ward_office_name(w.number, w.name), parent,
                {"kn": f"ವಾರ್ಡ್ {w.number} {names['kn']} ಕಚೇರಿ"} if (names or {}).get("kn") else None))
        for code in covering:
            office_wards.setdefault(code, set()).add(ward_key)

    before_offices = set((await session.scalars(select(Office.code).where(Office.active))).all())
    await _bulk_upsert(session, Office, list(offices.values()), ["agency_id", "kind", "name", "names", "active"])
    office_ids = dict((await session.execute(select(Office.code, Office.id))).all())
    parent_rows = [{"id": office_ids[c], "parent_id": office_ids[p] if p else None} for c, p in parents.items()]
    stage = await _stage(session, "offices", ["id", "parent_id"], parent_rows)
    await session.execute(text(f"""
        UPDATE offices o SET parent_id = s.parent_id FROM {stage} s
        WHERE o.id = s.id AND o.parent_id IS DISTINCT FROM s.parent_id"""))
    if stale := before_offices - offices.keys():
        await session.execute(update(Office).where(Office.code.in_(stale)).values(active=False))
    res.counts["offices"] = len(offices)
    res.counts["offices_deactivated"] = len(stale)

    links = [{"office_id": office_ids[c], "ward_key": k} for c, keys in office_wards.items() for k in keys]
    stage = await _stage(session, "office_wards", ["office_id", "ward_key"], links)
    await session.execute(text(f"""
        DELETE FROM office_wards o WHERE NOT EXISTS (
            SELECT 1 FROM {stage} s WHERE s.office_id = o.office_id AND s.ward_key = o.ward_key)"""))
    await session.execute(text(f"""
        INSERT INTO office_wards (office_id, ward_key) SELECT office_id, ward_key FROM {stage}
        ON CONFLICT DO NOTHING"""))
    res.counts["wards_covered"] = len({k for keys in office_wards.values() for k in keys})

    # ---- posts from templates
    positions = [{"code": f"{code}/{t['role']}", "office_id": office_ids[code], "role": t["role"],
                  "department": t["department"], "title": t["title"], "rank": rank, "active": True}
                 for code, o in offices.items() for rank, t in enumerate(templates.get(o["kind"], []))]
    before_posts = set((await session.scalars(select(Position.code).where(Position.active))).all())
    await _bulk_upsert(session, Position, positions, ["office_id", "role", "department", "title", "rank", "active"])
    stale = before_posts - {p["code"] for p in positions}
    for chunk in (list(stale)[i:i + 5000] for i in range(0, len(stale), 5000)):
        await session.execute(update(Position).where(Position.code.in_(chunk)).values(active=False))
    res.counts["positions"] = len(positions)
    res.counts["positions_deactivated"] = len(stale)

    # ---- routing defaults (the file seeds rules that don't exist yet; admins change them by upload)
    categories = set((await session.scalars(select(Category.id))).all())
    for i, row in enumerate(_read(reference_dir / "routing.csv"), start=2):
        if row["category_id"] not in categories:
            errors.append(f"routing line {i}: unknown category {row['category_id']!r}")
            continue
        if row["department"] not in DEPARTMENTS:
            errors.append(f"routing line {i}: unknown department {row['department']!r}")
        if row["scope"] != NATIONAL and row["scope"] not in agencies:
            errors.append(f"routing line {i}: unknown scope {row['scope']!r}")
        if row["agency_code"] and row["agency_code"] not in agencies:
            errors.append(f"routing line {i}: unknown agency {row['agency_code']!r}")
        exists = await session.scalar(select(RoutingRule.id).where(
            RoutingRule.scope == row["scope"], RoutingRule.category_id == row["category_id"]))
        if exists is None:
            session.add(RoutingRule(scope=row["scope"], category_id=row["category_id"], department=row["department"],
                                    agency_code=row["agency_code"] or None, note=row["note"] or None))
            res.counts["routing_rules_added"] += 1

    if include_demo:
        res.counts["placeholders"] = await fill_placeholders(session, demo_email)

    if errors:
        await session.rollback()
        raise DirectoryError(errors)
    report = res.report()
    session.add(DirectoryImport(kind="sync", mode="structure", actor="system", files=res.files, report=report,
                                fingerprint=fp))
    await session.commit()
    return report


# --------------------------------------------------------------------------- placeholders (demo mode)
PLACEHOLDER_NOTE = "Generated placeholder (fictional person)"
# Fictional names drawn from across India (deterministic per post, so they don't reshuffle on every sync).
_FIRST = ["Aarti", "Abdul", "Anitha", "Arjun", "Bhavna", "Deepak", "Farida", "Gurpreet", "Harini", "Imran", "Jyoti",
          "Kavitha", "Lalit", "Meera", "Naveen", "Pallavi", "Priya", "Rahul", "Rekha", "Sandeep", "Shruthi",
          "Suresh", "Tanvi", "Usha", "Vikram", "Zoya", "Biswajit", "Lalremruati", "Tenzin", "Joseph"]
_LAST = ["Sharma", "Iyer", "Das", "Singh", "Patel", "Reddy", "Nair", "Khan", "Banerjee", "Joshi", "Kaur", "Gowda",
         "Rao", "Menon", "Mishra", "Chatterjee", "Desai", "Pillai", "Yadav", "Naidu", "Fernandes", "Bora",
         "Hazarika", "Kulkarni", "Shetty", "Sangma", "Thakur", "Verma"]


def placeholder_name(code: str) -> str:
    """Deterministic fictional name per post, so placeholders don't change on every sync."""
    h = int(hashlib.sha256(code.encode()).hexdigest(), 16)
    return f"{_FIRST[h % len(_FIRST)]} {_LAST[(h // len(_FIRST)) % len(_LAST)]}"


def placeholder_email(code: str, demo_email: str | None) -> str:
    return demo_email or f"{slug(code.replace('/', '.'))}@demo.aasha.invalid"


async def fill_placeholders(session: AsyncSession, demo_email: str | None) -> int:
    """Give every post with no contact (or an older placeholder) a fictional holder and the demo email, in bulk.
    Real contacts set by an admin upload are never overwritten."""
    rows = (await session.execute(select(
        Position.id, Position.code, Position.holder_name, Position.email, Position.contact_status).where(
        Position.active,
        ((Position.contact_status == "unverified") & Position.holder_name.is_(None) & Position.email.is_(None))
        | ((Position.contact_status == "demo") & (Position.notes == PLACEHOLDER_NOTE))))).all()
    changes = []
    for pid, code, holder, email, status in rows:
        name, new_email = placeholder_name(code), placeholder_email(code, demo_email)
        if (holder, email, status) != (name, new_email, "demo"):
            changes.append({"id": pid, "holder_name": name, "email": new_email, "phone": None,
                            "contact_status": "demo", "notes": PLACEHOLDER_NOTE, "source_url": None,
                            "verified_at": None, "verified_by": None})
    for i in range(0, len(changes), 5000):
        await session.execute(update(Position), changes[i:i + 5000])
    return len(changes)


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
        "description": "One row per post; only the posts in the file change. Columns you leave out of the file "
                       "keep their stored values; a blank cell in a column you include clears that field. "
                       "Download the current contacts, edit them in a spreadsheet, save as CSV (UTF-8) and "
                       "upload. Extra columns such as office and title in the export are ignored.",
        "key": "position_code",
        "fields": [
            FieldSpec("position_code", True, "The post, as listed in the export (office code / role). Office codes: "
                      "IN-<state> (state), DIST-<state>-<district>, ULB-<code> (city or town), .../W/<n> (ward).",
                      example="ULB-802969/W/12/ae_works"),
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
            FieldSpec("scope", True, "Where the rule applies; the most specific wins: * = all of India, IN-<state> = "
                      "a state (IN-27 Maharashtra), or a city / town / authority code from the export.",
                      example="IN-27"),
            FieldSpec("category_id", True, "Complaint category id.", example="garbage"),
            FieldSpec("department", True, "Department whose posts handle it.", allowed=tuple(sorted(DEPARTMENTS)),
                      example="swm"),
            FieldSpec("agency_code", False, "Another agency that handles it instead (e.g. a city's water board).",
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
            # only the columns the file has: a column left out keeps the stored value (see _merge)
            rows.append((i, {f: row.get(f) or "" for f in names if f in header}))
    if not rows:
        return [], ["the file has no data rows"]
    return rows, []


_CONTACT_COLS = ("holder_name", "email", "phone", "contact_status", "source_url", "verified_at", "verified_by",
                 "notes")


_CONTACT_FIELDS = {"holder_name": "holder_name", "email": "email", "phone": "phone", "status": "contact_status",
                   "source_url": "source_url", "verified_at": "verified_at", "verified_by": "verified_by",
                   "notes": "notes"}


def _merge(row: dict[str, str], current: Any) -> dict[str, str]:
    """The row as it will be stored: columns the file has (a blank cell clears that field), the stored value for
    columns it left out. Validation runs on this, so a slim file is checked against the full contact."""
    merged = {"position_code": row["position_code"]}
    for col, attr in _CONTACT_FIELDS.items():
        if col in row:
            merged[col] = row[col]
        else:
            value = getattr(current, attr, None) if current is not None else None
            merged[col] = value.isoformat() if isinstance(value, date) else (value or "")
    return merged


def _contact_values(row: dict[str, str]) -> dict[str, Any]:
    return {"holder_name": row["holder_name"] or None, "email": row["email"] or None, "phone": row["phone"] or None,
            "contact_status": row["status"], "source_url": row["source_url"] or None,
            "verified_at": date.fromisoformat(row["verified_at"]) if row["verified_at"] else None,
            "verified_by": row["verified_by"] or None, "notes": row["notes"] or None}


PREVIEW_CHANGES = 100
PREVIEW_ERRORS = 200


def _trimmed(plan: dict[str, Any]) -> dict[str, Any]:
    """The JSON preview carries the first rows and the totals; the full list is in the CSV report."""
    errors, changes = plan.get("errors", []), plan.get("changes", [])
    return plan | {"errors": errors[:PREVIEW_ERRORS], "errors_total": len(errors),
                   "changes": changes[:PREVIEW_CHANGES], "changes_total": len(changes)}


async def plan_upload(session: AsyncSession, kind: str, content: bytes, *, mode: str = "update",
                      demo_email: str | None = None, today: date | None = None, full: bool = False) -> dict[str, Any]:
    """Validate an upload and compute what it would change. Nothing is written. `full` keeps every row."""
    plan = await _plan(session, kind, content, mode=mode, demo_email=demo_email, today=today or date.today())
    plan.pop("_apply", None)
    return plan if full else _trimmed(plan)


def plan_report_csv(plan: dict[str, Any]) -> str:
    """Every problem and every change of a checked upload, one per line, for review in a spreadsheet."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["type", "post", "title", "office", "field", "current", "new", "problem"])
    for e in plan["errors"]:
        w.writerow(["problem", "", "", "", "", "", "", e])
    for c in plan["changes"]:
        for name, (old, new) in (c.get("fields") or {}).items():
            w.writerow(["change", c.get("key"), c.get("title") or "", c.get("office") or "", name,
                        old or "", new or "", ""])
    return out.getvalue()


async def apply_upload(session: AsyncSession, kind: str, content: bytes, *, mode: str = "update", actor: str,
                       filename: str, demo_email: str | None = None, demo: bool = False,
                       today: date | None = None) -> dict[str, Any]:
    """Validate and apply in one transaction, with an audit record holding the uploaded file itself."""
    plan = await _plan(session, kind, content, mode=mode, demo_email=demo_email, today=today or date.today())
    apply = plan.pop("_apply", None)
    if plan["errors"]:
        return _trimmed(plan)
    await apply()
    if kind == "contacts" and demo:
        plan["summary"]["placeholders"] = await fill_placeholders(session, demo_email)
    session.add(DirectoryImport(
        kind=kind, mode=mode, actor=actor, filename=filename[:200], content=content.decode("utf-8-sig"),
        files={filename[:200]: hashlib.sha256(content).hexdigest()[:16]}, report=plan["summary"]))
    await session.commit()
    plan["applied"] = True
    return _trimmed(plan)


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


def _state_of_posts():
    return select(Position, Agency.state_code).join(Office, Office.id == Position.office_id).join(
        Agency, Agency.id == Office.agency_id).where(Position.active)


async def _plan_contacts(session, rows, *, mode, demo_email, today) -> dict[str, Any]:
    codes = list({row["position_code"] for _, row in rows})
    posts: dict[str, Position] = {}
    states: set[str | None] = set()
    for i in range(0, len(codes), 5000):
        for p, sc in (await session.execute(_state_of_posts().where(Position.code.in_(codes[i:i + 5000])))).all():
            posts[p.code] = p
            states.add(sc)
    errors: list[str] = []
    seen: dict[str, int] = {}
    merged: dict[str, dict[str, str]] = {}
    changes: list[dict[str, Any]] = []
    summary: Counter = Counter()
    for line, row in rows:
        code = row["position_code"]
        if code in seen:
            errors.append(f"line {line} ({code}): duplicate of line {seen[code]}")
            continue
        seen[code] = line
        row = merged[code] = _merge(row, posts.get(code))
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
    resets: list[str] = []
    if mode == "replace":  # only within the states this file covers: a Pune file never clears Chennai's contacts
        filled = (Position.holder_name.is_not(None) | Position.email.is_not(None) | Position.phone.is_not(None))
        for p, _ in (await session.execute(_state_of_posts().where(
                Agency.state_code.in_([s for s in states if s]), filled))).all():
            if p.code not in seen:
                posts[p.code] = p
                resets.append(p.code)
        summary["states"] = len([s for s in states if s])
    summary["cleared"] = len(resets)

    async def apply() -> None:
        for code, row in merged.items():
            p = posts[code]
            for k, v in _contact_values(row).items():
                setattr(p, k, v)
        for code in resets:
            p = posts[code]
            for k in _CONTACT_COLS:
                setattr(p, k, "unverified" if k == "contact_status" else None)

    return {"errors": errors, "summary": dict(summary), "changes": changes, "applied": False, "_apply": apply}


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
        if row["scope"] != NATIONAL and row["scope"] not in agencies:
            errors.append(f"{where}: unknown scope agency")
        if row.get("agency_code") and row["agency_code"] not in agencies:
            errors.append(f"{where}: unknown agency_code")
        old = current.get((row["scope"], row["category_id"]))
        for col in ("agency_code", "note"):   # left out of the file: keep what is stored
            if col not in row:
                row[col] = (getattr(old, col) or "") if old else ""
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

    return {"errors": errors, "summary": dict(summary), "changes": changes, "applied": False, "_apply": apply}


async def export_csv(session: AsyncSession, kind: str, state_code: str | None = None) -> str:
    """Current data in the upload format (plus read-only helper columns), for edit-and-re-upload. Contacts are
    exported per state (all of India is over 100,000 posts)."""
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "contacts":
        w.writerow(["position_code", "office", "title", "department", "holder_name", "email", "phone", "status",
                    "source_url", "verified_at", "verified_by", "notes"])
        query = _state_of_posts().order_by(Position.code)
        if state_code:
            query = query.where(Agency.state_code == state_code)
        for p, _ in (await session.execute(query)).all():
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


async def _rule(session: AsyncSession, category_id: str, scopes: list[str]) -> RoutingRule | None:
    """The most specific routing rule: the first scope in `scopes` that has one."""
    rules = {r.scope: r for r in await session.scalars(select(RoutingRule).where(
        RoutingRule.category_id == category_id, RoutingRule.scope.in_(scopes)))}
    return next((rules[s] for s in scopes if s in rules), None)


async def _ward_offices(session: AsyncSession, issue: Issue) -> list[Office]:
    key = await session.scalar(text("SELECT key FROM boundary_datasets WHERE id = :i"), {"i": issue.ward.dataset_id})
    return list(await session.scalars(
        select(Office).join(OfficeWard, OfficeWard.office_id == Office.id)
        .where(OfficeWard.ward_key == f"{key}:{issue.ward.external_id}", Office.active)))


async def responsible_for(session: AsyncSession, issue: Issue) -> Responsibility:
    """Ordered chain of posts for an issue, anywhere in India:
    urban (the issue has a ward): ward -> zone -> city / town -> state;
    rural or unmapped (no ward): the district office of the issue's area -> state.
    A routing rule (most specific of: body, its parent authority, state, all India) picks the department, or a
    separate agency such as a water board. Department posts come before general ones at each level; the first
    post with a verified email is the recipient."""
    if issue.ward is not None:
        offices = await _ward_offices(session, issue)
        body = next((o for o in offices if o.kind in ("corporation", "municipality")), None)
        if body is None:
            return Responsibility(status="no_directory")
    else:
        sc = state_code_for(issue.area.state) if issue.area else None
        if sc is None:
            return Responsibility(status="no_ward")
        body = await session.scalar(select(Office).where(
            Office.code == district_agency_code(sc, issue.area.district), Office.active))
        if body is None:
            return Responsibility(status="no_directory")
        offices = [body]
    body_agency = await session.get(Agency, body.agency_id)
    sc = body_agency.state_code
    scopes = [body_agency.code, body_agency.parent_code, state_agency_code(sc) if sc else None, NATIONAL]
    rule = await _rule(session, issue.category_id, [s for s in scopes if s])
    if rule is None:
        return Responsibility(status="no_directory", agency=body_agency)

    agency = body_agency
    if rule.agency_code:  # a separate agency (water board...) instead of the city
        agency = await session.scalar(select(Agency).where(Agency.code == rule.agency_code))
        offices = list(await session.scalars(select(Office).where(Office.agency_id == agency.id, Office.active)))
    if sc:
        state_office = await session.scalar(select(Office).where(Office.code == state_agency_code(sc), Office.active))
        if state_office is not None and state_office not in offices:
            offices.append(state_office)
    offices.sort(key=lambda o: OFFICE_LEVEL.get(o.kind, 9))
    chain: list[Step] = []
    for o in offices:
        posts = list(await session.scalars(select(Position).where(
            Position.office_id == o.id, Position.active,
            Position.department.in_([rule.department, "general"]))))
        posts.sort(key=lambda p: (p.department == "general", p.rank))  # department posts first
        chain.extend(Step(OFFICE_LEVEL.get(o.kind, 9), o, p) for p in posts)
    result = Responsibility(status="routed", department=rule.department, agency=agency, chain=chain, note=rule.note)
    if result.recipient() is None:
        result.status = "needs_contact"
    return result
