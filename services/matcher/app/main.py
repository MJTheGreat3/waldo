"""Waldo matcher. P1 skeleton: probes, model info, metrics.

/embed and /similarity arrive with the real model in P3.
"""

import asyncio
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    Info,
    generate_latest,
)

from app import model
from app.logs import request_id, setup_logging

SERVICE = "matcher"
VERSION = os.getenv("APP_VERSION", "dev")

setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("waldo.matcher")

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["method", "route"])
MODEL_READY = Gauge("matcher_model_ready", "1 when the model is loaded and serving")
MODEL_INFO = Info("matcher_model", "Model identity and image version")
# Defined now so dashboards and alerts can be built before P3 fills them in.
INFERENCE_SECONDS = Histogram(
    "matcher_inference_duration_seconds", "Embedding inference time", ["model_version"]
)
INFERENCE_ERRORS = Counter(
    "matcher_inference_errors_total", "Failed inferences", ["model_version", "reason"]
)


async def _load() -> None:
    await asyncio.to_thread(model.load_model)
    MODEL_READY.set(1 if model.state.status == "ready" else 0)
    if model.state.status == "ready":
        MODEL_INFO.info(
            {
                "name": model.state.info["name"],
                "version": model.state.info["version"],
                "image_version": VERSION,
            }
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    MODEL_READY.set(0)
    task = asyncio.create_task(_load())
    yield
    task.cancel()


app = FastAPI(title="Waldo matcher", version=VERSION, lifespan=lifespan)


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
        route = getattr(request.scope.get("route"), "path", "unmatched")
        REQUESTS.labels(request.method, route, str(status)).inc()
        LATENCY.labels(request.method, route).observe(elapsed)
        if route not in ("/health", "/ready", "/metrics"):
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


@app.get("/health")
async def health() -> dict:
    """Liveness: the process is up. Does not depend on the model."""
    return {"status": "ok", "version": VERSION}


@app.get("/ready")
async def ready() -> JSONResponse:
    """Readiness: fails until the model is loaded, so no traffic reaches a cold pod."""
    body = {"status": model.state.status}
    if model.state.error:
        body["error"] = model.state.error
    return JSONResponse(body, status_code=200 if model.state.status == "ready" else 503)


@app.get("/model-info")
async def model_info() -> JSONResponse:
    if model.state.status != "ready":
        return JSONResponse({"status": model.state.status}, status_code=503)
    return JSONResponse({**model.state.info, "image_version": VERSION})


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
