"""Builds a FastAPI app with the cross-cutting pieces every service needs:

* request ids (accepted from / returned in `X-Request-ID`, put on every log line, forwarded downstream)
* structured logs (`LOG_FORMAT=json` for log shippers, readable text by default)
* `/health` (liveness), `/ready` (readiness: dependencies reachable)
* FastAPI's native OpenTelemetry instrumentation: HTTP metrics exposed for Prometheus at `/metrics`
  (internal ports only: the public gateway routes nothing but `/api/*`); traces are exported over OTLP
  when configured (`FASTAPI_OTEL_AUTO_CONFIGURE=true` + the standard `OTEL_EXPORTER_OTLP_*` variables)
* one JSON error shape for unhandled exceptions
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from prometheus_client import make_asgi_app

from .config import BaseServiceSettings

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]
ReadyCheck = Callable[[], Awaitable[None]]

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_UNLOGGED = {"/health", "/ready", "/metrics"}


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
            "service": self.service, "logger": record.name, "request_id": getattr(record, "request_id", "-"),
            "msg": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str, service: str, fmt: str = "text") -> None:
    handler = logging.StreamHandler()
    handler.addFilter(_RequestIdFilter())
    handler.setFormatter(JsonFormatter(service) if fmt == "json" else logging.Formatter(
        f"%(asctime)s %(levelname)s [{service}] %(name)s [%(request_id)s]: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())


_meter_provider: MeterProvider | None = None


def meter_provider(service: str) -> MeterProvider:
    """One per process: the Prometheus reader registers itself with the default registry."""
    global _meter_provider
    if _meter_provider is None:
        _meter_provider = MeterProvider(resource=Resource.create({SERVICE_NAME: service}),
                                        metric_readers=[PrometheusMetricReader()])
    return _meter_provider


def create_app(
    settings: BaseServiceSettings,
    *,
    title: str,
    lifespan: Lifespan | None = None,
    ready_checks: dict[str, ReadyCheck] | None = None,
) -> FastAPI:
    configure_logging(settings.log_level, settings.service_name, settings.log_format)
    settings.check_production_safety()
    log = logging.getLogger("http")

    app = FastAPI(
        title=title, lifespan=lifespan, docs_url="/docs", openapi_url="/openapi.json",
        telemetry={"meter_provider": meter_provider(settings.service_name),
                   "exclude": lambda scope: scope.get("path") in _UNLOGGED},
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["x-request-id"] = rid
            if request.url.path not in _UNLOGGED:
                log.info("%s %s -> %s (%.0fms)", request.method, request.url.path, response.status_code,
                         (time.perf_counter() - start) * 1000)
            return response
        finally:
            request_id_var.reset(token)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Runs outside the middleware above (Starlette's error layer): restore the id from the request.
        rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex[:12]
        token = request_id_var.set(rid)
        try:
            log.error("unhandled error %s %s", request.method, request.url.path, exc_info=exc)
        finally:
            request_id_var.reset(token)
        return JSONResponse({"detail": "Internal server error", "request_id": rid}, 500,
                            headers={"x-request-id": rid})

    @app.get("/health", include_in_schema=False)
    async def health() -> dict:
        """Liveness: the process is up."""
        return {"status": "ok", "service": settings.service_name}

    @app.get("/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        """Readiness: every dependency this service needs answers."""
        checks: dict[str, str] = {}
        for name, check in (ready_checks or {}).items():
            try:
                await check()
                checks[name] = "ok"
            except Exception as exc:  # noqa: BLE001 - report any failure as not ready
                checks[name] = f"error: {type(exc).__name__}"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ok" if ok else "unavailable", "checks": checks}, 200 if ok else 503)

    app.mount("/metrics", make_asgi_app())
    return app
