"""HTTP client for issue-service. The agent never touches complaint tables: it acts on the user's
behalf by forwarding their bearer token, so issue-service enforces every rule (dedup, who may vote,
deletion window...)."""
from __future__ import annotations

import time
from typing import ClassVar

import httpx

from aasha_common.app_factory import request_id_var

_pool: httpx.AsyncClient | None = None


def http_pool() -> httpx.AsyncClient:
    """One pooled client per process (opened lazily, closed on shutdown)."""
    global _pool
    if _pool is None or _pool.is_closed:
        _pool = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0),
                                  limits=httpx.Limits(max_connections=100, max_keepalive_connections=20))
    return _pool


async def close_pool() -> None:
    if _pool is not None and not _pool.is_closed:
        await _pool.aclose()


class ServiceError(RuntimeError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


class IssueClient:
    _cache: ClassVar[dict[str, tuple[float, object]]] = {}  # reference data, shared by all requests
    _TTL = 300.0

    def __init__(self, base_url: str, token: str | None) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    @property
    def logged_in(self) -> bool:
        return bool(self.headers)

    async def _req(self, method: str, path: str, **kw) -> dict | list:
        try:
            headers = {**self.headers, "x-request-id": request_id_var.get()}
            r = await http_pool().request(method, self.base_url + path, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise ServiceError(503, f"issue-service unreachable: {exc}") from exc
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ServiceError(r.status_code, str(detail))
        return r.json() if r.content else {}

    async def _cached(self, key: str, path: str) -> list[dict]:
        hit = IssueClient._cache.get(key)
        if hit and time.monotonic() - hit[0] < self._TTL:
            return hit[1]  # type: ignore[return-value]
        data = await self._req("GET", path)
        IssueClient._cache[key] = (time.monotonic(), data)
        return data  # type: ignore[return-value]

    # ---- reference data (public, cached)
    async def categories(self) -> list[dict]:
        return await self._cached("categories", "/api/issues/categories")

    async def areas(self) -> list[dict]:
        return await self._cached("areas", "/api/issues/areas")

    async def geocode(self, lat: float, lng: float) -> dict:
        return await self._req("GET", "/api/issues/geocode", params={"lat": lat, "lng": lng})  # type: ignore

    # ---- reads
    async def nearby(self, lat: float, lng: float, category: str | None = None,
                     radius_m: float | None = None) -> list[dict]:
        params: dict = {"lat": lat, "lng": lng}
        if category:
            params["category"] = category
        if radius_m:
            params["radius_m"] = radius_m
        return await self._req("GET", "/api/issues/nearby", params=params)  # type: ignore[return-value]

    async def list_issues(self, **params) -> dict:
        clean = {k: v for k, v in params.items() if v is not None}
        return await self._req("GET", "/api/issues", params=clean)  # type: ignore[return-value]

    async def my_issues(self, status: str = "all", limit: int = 20, category: str | None = None) -> list[dict]:
        """The user's most recent complaints (first page only)."""
        page = await self.list_issues(mine="true", status=status, limit=limit, category=category)
        return page["items"]

    async def count_mine(self, status: str = "all", category: str | None = None) -> int:
        page = await self.list_issues(mine="true", status=status, category=category, limit=1, include_total="true")
        return int(page.get("total") or 0)

    async def mine_among(self, ids: list[str]) -> list[dict]:
        """Which of these issues the user has reported (one query, however many complaints they have)."""
        if not ids:
            return []
        page = await self.list_issues(mine="true", ids=",".join(ids[:50]), limit=50)
        return page["items"]

    async def my_issue_by_code(self, code: str) -> dict | None:
        page = await self.list_issues(mine="true", code=code, limit=1)
        return page["items"][0] if page["items"] else None

    async def by_code(self, code: str) -> dict | None:
        page = await self.list_issues(code=code, limit=1)
        return page["items"][0] if page["items"] else None

    async def issue(self, issue_id: str) -> dict:
        return await self._req("GET", f"/api/issues/{issue_id}")  # type: ignore[return-value]

    # ---- writes (issue-service authorises each one)
    async def create_report(self, payload: dict) -> dict:
        return await self._req("POST", "/api/issues/reports", json=payload)  # type: ignore[return-value]

    async def vote(self, issue_id: str, vote: str) -> dict:
        return await self._req("POST", f"/api/issues/{issue_id}/votes", json={"vote": vote})  # type: ignore

    async def withdraw(self, report_id: str) -> dict:
        return await self._req("DELETE", f"/api/issues/reports/{report_id}")  # type: ignore[return-value]
