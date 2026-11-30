"""Idempotent seeding of reference data and (optionally) demo issues."""
import logging
import random
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aasha_common.auth import CurrentUser
from aasha_common.demo import DEMO_USERS

from .geo import Geocoder
from .models import Area, Category, Issue, Officer
from .schemas import ReportCreate
from .seed_data import (
    AREA_NAMES, AREAS, CATEGORIES, CATEGORY_SPOKEN, DEMO_FIRST, DEMO_ISSUES, DEMO_LAST, HIGHER_DESIGNATION, LOCAL_DESIGNATIONS,
)
from .service import IssueService, utcnow

log = logging.getLogger(__name__)


async def upgrade_schema(session: AsyncSession) -> None:
    """Tiny in-place upgrades for databases created by earlier prototype builds (Alembic later)."""
    await session.execute(text("ALTER TABLE categories ADD COLUMN IF NOT EXISTS names JSON"))
    await session.execute(text("ALTER TABLE categories DROP COLUMN IF EXISTS name_kn"))
    await session.execute(text("ALTER TABLE issues ADD COLUMN IF NOT EXISTS titles JSON"))
    await session.execute(text("ALTER TABLE categories ADD COLUMN IF NOT EXISTS spoken JSON"))
    await session.execute(text("ALTER TABLE areas ADD COLUMN IF NOT EXISTS names JSON"))
    # Earlier builds stored mechanical "<category> - <Area>" local titles; drop them so replies use the
    # natural phrasing built from spoken category + local area names instead.
    for lang in ("kn", "hi"):
        await session.execute(text(
            f"UPDATE issues SET titles = (titles::jsonb - '{lang}')::json WHERE titles->>'{lang}' LIKE '% - %'"))
    await session.commit()


async def seed_reference(session: AsyncSession) -> None:
    for order, (cid, names, icon, dept, radius, window, delete_h, kws) in enumerate(CATEGORIES):
        cat = await session.get(Category, cid) or Category(id=cid)
        cat.name_en, cat.names, cat.icon, cat.department = names["en"], names, icon, dept
        cat.dedup_radius_m, cat.dedup_window_days, cat.deletion_window_hours = radius, window, delete_h
        cat.keywords, cat.sort_order = kws, order
        cat.spoken = CATEGORY_SPOKEN.get(cid)
        session.add(cat)

    if not await session.scalar(select(func.count()).select_from(Area)):
        for name, city, district, state, lat, lng in AREAS:
            session.add(Area(name=name, city=city, district=district, state=state, lat=lat, lng=lng))
        await session.flush()
    for area in (await session.scalars(select(Area).where(Area.name.in_(list(AREA_NAMES))))).all():
        kn, hi = AREA_NAMES[area.name]
        area.names = {"kn": kn, "hi": hi}

    if not await session.scalar(select(func.count()).select_from(Officer)):
        rnd = random.Random(42)
        person = lambda: f"{rnd.choice(DEMO_FIRST)} {rnd.choice(DEMO_LAST)} (demo)"  # noqa: E731
        areas = (await session.scalars(select(Area))).all()
        for area in areas:
            slug = area.name.lower().replace(" ", "").replace("-", "")
            for dept, designation in LOCAL_DESIGNATIONS.items():
                session.add(Officer(
                    area_id=area.id, state=area.state, district=area.district, level="local", department=dept,
                    designation=designation, name=person(),
                    email=f"{dept.split()[0].lower()}.{slug}@demo.aasha.invalid",
                ))
        for district, state in {(a.district, a.state) for a in areas}:
            slug = district.lower().replace(" ", "")
            session.add(Officer(
                area_id=None, state=state, district=district, level="higher", department="All departments",
                designation=HIGHER_DESIGNATION, name=person(), email=f"commissioner.{slug}@demo.aasha.invalid",
            ))
    await session.commit()


async def seed_demo_issues(session: AsyncSession, geocoder: Geocoder) -> None:
    if await session.scalar(select(func.count()).select_from(Issue)):
        return
    users = [CurrentUser(id=u["id"], nickname=u["nickname"], token="") for u in DEMO_USERS]
    areas = {a.name: a for a in (await session.scalars(select(Area))).all()}
    now = utcnow()
    for area_name, cat, title, desc, days_ago, reporters, resolvers, dlat, dlng, severity in DEMO_ISSUES:
        area = areas[area_name]
        svc = IssueService(session, geocoder)
        start = now - timedelta(days=days_ago)
        created = None
        for i, idx in enumerate(reporters):
            body = ReportCreate(
                category_id=cat, title=title, description=desc, severity=severity,
                lat=area.lat + dlat + i * 0.00005, lng=area.lng + dlng, language="en", source="voice",
            )
            created = await svc.create_report(users[idx], body, now=start + timedelta(hours=6 * i))
        for j, idx in enumerate(resolvers):
            await svc.vote(users[idx], created.issue.id, "resolved",
                           now=start + timedelta(days=max(1, days_ago // 2), hours=j))
    await session.commit()
    log.info("seeded %s demo issues", len(DEMO_ISSUES))
