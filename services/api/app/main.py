"""Waldo API. P1 skeleton: health, readiness, metrics, request logging."""

import logging
import os
from collections.abc import Awaitable, Callable

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from waldo_common.http import instrument
from waldo_common.logs import setup_logging

from app.deps import dependency_checks

SERVICE = "api"
VERSION = os.getenv("APP_VERSION", "dev")

setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("waldo.api")

# Readiness checks for dependencies. Each returns True when healthy.
ReadyCheck = Callable[[], Awaitable[bool]]
ready_checks: dict[str, ReadyCheck] = dependency_checks()

app = FastAPI(title="Waldo API", version=VERSION)

instrument(app, quiet=("/health", "/metrics"))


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
