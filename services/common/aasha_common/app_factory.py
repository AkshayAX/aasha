"""Builds a FastAPI app with the cross-cutting pieces every service needs."""
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import BaseServiceSettings

Hook = Callable[[FastAPI], Awaitable[None]]


def configure_logging(level: str, service: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format=f"%(asctime)s %(levelname)s [{service}] %(name)s: %(message)s",
    )


def create_app(
    settings: BaseServiceSettings,
    *,
    title: str,
    on_startup: Hook | None = None,
    on_shutdown: Hook | None = None,
) -> FastAPI:
    configure_logging(settings.log_level, settings.service_name)
    log = logging.getLogger("http")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if on_startup:
            await on_startup(app)
        yield
        if on_shutdown:
            await on_shutdown(app)

    app = FastAPI(title=title, lifespan=lifespan, docs_url="/docs", openapi_url="/openapi.json")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error id=%s %s %s", request_id, request.method, request.url.path)
            response = JSONResponse({"detail": "Internal server error", "request_id": request_id}, 500)
        response.headers["x-request-id"] = request_id
        if request.url.path != "/health":
            log.info(
                "%s %s -> %s (%.0fms) id=%s",
                request.method, request.url.path, response.status_code,
                (time.perf_counter() - start) * 1000, request_id,
            )
        return response

    @app.get("/health", include_in_schema=False)
    async def health() -> dict:
        return {"status": "ok", "service": settings.service_name}

    return app
