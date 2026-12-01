"""Waldo API: health, readiness, metrics, request logging and the domain routers."""

import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from waldo_common.http import instrument
from waldo_common.logs import setup_logging

from app.accounts.routes import router as accounts_router
from app.admin.routes import router as admin_router
from app.claims.routes import router as claims_router
from app.deps import dependency_checks
from app.listings.routes import router as listings_router
from app.matches.routes import router as matches_router
from app.moderation.routes import router as moderation_router
from app.notifications.routes import router as notifications_router
from app.photos.routes import router as photos_router

SERVICE = "api"
VERSION = os.getenv("APP_VERSION", "dev")

setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("waldo.api")

# Readiness checks for dependencies. Each returns True when healthy.
ReadyCheck = Callable[[], Awaitable[bool]]
ready_checks: dict[str, ReadyCheck] = dependency_checks()



@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # One Redis connection pool for sessions and rate limits.
    app.state.redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    yield
    await app.state.redis.aclose()


app = FastAPI(title="Waldo API", version=VERSION, lifespan=lifespan)

instrument(app, quiet=("/health", "/metrics"))
app.include_router(accounts_router)
app.include_router(listings_router)
app.include_router(photos_router)
app.include_router(matches_router)
app.include_router(notifications_router)
app.include_router(claims_router)
app.include_router(moderation_router)
app.include_router(admin_router)


@app.get("/health/live")
async def live() -> dict:
    return {"status": "ok", "version": VERSION}


@app.get("/health/ready")
async def ready() -> JSONResponse:
    results = {}
    for name, check in ready_checks.items():
        try:
            results[name] = await check()
        except Exception:
            log.exception("readiness check failed", extra={"check": name})
            results[name] = False
    ok = all(results.values())
    return JSONResponse(
        {"status": "ok" if ok else "unavailable", "checks": results},
        status_code=200 if ok else 503,
    )
