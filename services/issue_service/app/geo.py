"""Geo helpers and pluggable reverse geocoding (GEOCODER_PROVIDER=local|nominatim).

Distances use the haversine formula in SQL with a bounding-box prefilter on (lat, lng)
indexes. That keeps the stack on the stock multi-arch Postgres image; PostGIS
(`ST_DWithin` on geography + GiST) is the drop-in upgrade for production scale.
"""
import logging
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Area, Ward

log = logging.getLogger(__name__)
EARTH_RADIUS_M = 6_371_000.0
M_PER_DEG_LAT = 111_320.0


def haversine_sql(lat_col, lng_col, lat: float, lng: float):
    """SQL expression for distance in metres between columns and a point."""
    dlat = func.radians(lat_col - lat) / 2
    dlng = func.radians(lng_col - lng) / 2
    a = func.power(func.sin(dlat), 2) + func.cos(func.radians(lat)) * func.cos(func.radians(lat_col)) * func.power(
        func.sin(dlng), 2
    )
    return 2 * EARTH_RADIUS_M * func.asin(func.sqrt(func.least(1.0, a)))


def bbox_filter(lat_col, lng_col, lat: float, lng: float, radius_m: float):
    dlat = radius_m / M_PER_DEG_LAT
    dlng = radius_m / (M_PER_DEG_LAT * max(math.cos(math.radians(lat)), 0.01))
    return and_(lat_col.between(lat - dlat, lat + dlat), lng_col.between(lng - dlng, lng + dlng))


@dataclass
class GeoResult:
    area: Area | None
    address: str | None
    ward: Ward | None = None


class Geocoder(ABC):
    name: str

    @abstractmethod
    async def reverse(self, session: AsyncSession, lat: float, lng: float) -> GeoResult: ...


class LocalGeocoder(Geocoder):
    """Nearest seeded area centroid within `max_km`. Works fully offline."""

    name = "local"

    def __init__(self, max_km: float = 25.0) -> None:
        self.max_m = max_km * 1000

    async def reverse(self, session: AsyncSession, lat: float, lng: float) -> GeoResult:
        dist = haversine_sql(Area.lat, Area.lng, lat, lng).label("d")
        row = (await session.execute(
            select(Area, dist).where(bbox_filter(Area.lat, Area.lng, lat, lng, self.max_m)).order_by(dist).limit(1)
        )).first()
        if row is None:
            return GeoResult(None, None)
        area = row[0]
        return GeoResult(area, f"Near {area.name}, {area.city}")


class NominatimGeocoder(Geocoder):
    """OpenStreetMap Nominatim; creates areas on the fly. Falls back to local on any failure."""

    name = "nominatim"

    def __init__(self, base_url: str, fallback: Geocoder) -> None:
        self.base_url = base_url.rstrip("/")
        self.fallback = fallback

    async def reverse(self, session: AsyncSession, lat: float, lng: float) -> GeoResult:
        try:
            async with httpx.AsyncClient(timeout=6, headers={"User-Agent": "aasha-civic-prototype/0.1"}) as c:
                r = await c.get(f"{self.base_url}/reverse",
                                params={"lat": lat, "lon": lng, "format": "jsonv2", "zoom": 16})
                r.raise_for_status()
                data = r.json()
            addr = data.get("address", {})
            name = addr.get("suburb") or addr.get("neighbourhood") or addr.get("village") or addr.get("town")
            city = addr.get("city") or addr.get("town") or addr.get("county") or name
            district = addr.get("state_district") or addr.get("county") or city
            state = addr.get("state")
            if not (name and state):
                return await self.fallback.reverse(session, lat, lng)
            area = await session.scalar(select(Area).where(Area.name == name, Area.state == state))
            if area is None:
                area = Area(name=name, city=city or name, district=district or name, state=state,
                            lat=lat, lng=lng, source="nominatim")
                session.add(area)
                await session.flush()
            return GeoResult(area, (data.get("display_name") or "")[:255] or None)
        except Exception as exc:  # noqa: BLE001
            log.warning("nominatim failed, using local geocoder: %s", exc)
            return await self.fallback.reverse(session, lat, lng)


async def ward_at(session: AsyncSession, lat: float, lng: float) -> Ward | None:
    """The current ward polygon containing the point (city layers beat the all-India layer)."""
    point = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
    return await session.scalar(
        select(Ward).where(Ward.current, func.ST_Covers(Ward.geom, point))
        .order_by(Ward.priority.desc(), Ward.id.desc()).limit(1))


async def locate(geocoder: Geocoder, session: AsyncSession, lat: float, lng: float) -> GeoResult:
    """Locality (for names / search) + ward (for routing). No ward = outside every loaded boundary."""
    geo = await geocoder.reverse(session, lat, lng)
    geo.ward = await ward_at(session, lat, lng)
    if geo.ward:
        geo.address = f"Ward {geo.ward.number} {geo.ward.name}, {geo.ward.body}"[:255]
    return geo


def build_geocoder(settings) -> Geocoder:
    local = LocalGeocoder(settings.geocoder_max_km)
    if settings.geocoder_provider.lower() == "nominatim":
        return NominatimGeocoder(settings.nominatim_url, local)
    return local
