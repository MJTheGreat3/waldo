"""Request ids, request metrics and access logs for a FastAPI service."""

import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from waldo_common.logs import request_id

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["method", "route"])

log = logging.getLogger("waldo.http")


def instrument(app: FastAPI, quiet: tuple[str, ...] = ("/health", "/metrics")) -> None:
    """Add the request middleware and /metrics to `app`.

    Requests whose route starts with a `quiet` prefix (probes, scrapes) are
    counted but not logged.
    """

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
            if not route.startswith(quiet):
                log.info(
                    "request",
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        # The template, so one route is one value in dashboards:
                        # /listings/{listing_id}.
                        "route": route,
                        "status": status,
                        "duration_ms": round(elapsed * 1000, 1),
                    },
                )
            request_id.reset(token)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
