"""Waldo API. P1 skeleton: health, readiness, metrics, request logging."""

import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from app.logs import request_id, setup_logging

SERVICE = "api"
VERSION = os.getenv("APP_VERSION", "dev")

setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("waldo.api")

REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["method", "route", "status"]
)
LATENCY = Histogram(
    "http_request_duration_seconds", "HTTP request latency", ["method", "route"]
)

# Readiness checks for dependencies, filled in as services are added
# (database and Redis in the next PRs). Each returns True when healthy.
ReadyCheck = Callable[[], Awaitable[bool]]
ready_checks: dict[str, ReadyCheck] = {}

app = FastAPI(title="Waldo API", version=VERSION)


@app.middleware("http")
async def observe(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    token = request_id.set(rid)
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["x-request-id"] = rid
        return response
    finally:
        elapsed = time.perf_counter() - start
        # Use the route template, not the raw path, to keep label cardinality low.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        REQUESTS.labels(request.method, route, str(status)).inc()
        LATENCY.labels(request.method, route).observe(elapsed)
        if not route.startswith(("/health", "/metrics")):
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 1),
                },
            )
        request_id.reset(token)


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


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
