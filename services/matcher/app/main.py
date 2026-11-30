"""Waldo matcher: image embeddings from a pinned DINOv2 model (ADR-002).

Internal only. The worker sends photo bytes to /embed and stores the vector;
ranking happens in Postgres with pgvector. /similarity compares two images
directly, for checks and demos.
"""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Gauge, Histogram, Info
from waldo_common.http import instrument
from waldo_common.logs import setup_logging

from app import model
from app.admission import Admission, Overloaded
from app.embedding import ImageError, decode

SERVICE = "matcher"
VERSION = os.getenv("APP_VERSION", "dev")

setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("waldo.matcher")

MODEL_READY = Gauge("matcher_model_ready", "1 when the model is loaded and serving")
MODEL_INFO = Info("matcher_model", "Model identity and image version")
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

instrument(app, quiet=("/health", "/ready", "/metrics"))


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


# Larger than anything the api stores: it re-encodes uploads (max 10 MB) to smaller JPEGs.
MAX_BYTES = 12 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
# One inference at a time; the session uses the pod's one core (INFERENCE_THREADS). At most
# INFERENCE_QUEUE requests wait behind it (about 150 ms each); the rest get a quick 503
# (app.admission). Four is about half a second of work.
admission = Admission(
    concurrency=int(os.getenv("INFERENCE_CONCURRENCY", "1")),
    max_waiting=int(os.getenv("INFERENCE_QUEUE", "4")),
)
QUEUE = Gauge("matcher_inference_queue", "Requests waiting for an inference slot")
QUEUE.set_function(lambda: admission.waiting)


def _error(status: int, reason: str, detail: str) -> HTTPException:
    INFERENCE_ERRORS.labels(model.state.info.get("version", "none"), reason).inc()
    return HTTPException(status, detail)


def _require_ready() -> None:
    if model.state.status != "ready":
        raise HTTPException(503, f"Model is {model.state.status}.")


async def _read_capped(request: Request) -> bytes:
    """The request body, refusing it as soon as it passes MAX_BYTES."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise _error(413, "too_large", "The image is too large.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise _error(413, "too_large", "The image is too large.")
    return bytes(body)


async def _embed(data: bytes) -> np.ndarray:
    try:
        image = decode(data)
    except ImageError as exc:
        raise _error(422, "bad_image", str(exc)) from exc
    version = model.state.info["version"]
    try:
        async with admission.slot():
            started = time.perf_counter()
            try:
                vector = await asyncio.to_thread(model.run, image)
            except Exception as exc:
                log.exception("inference failed")
                raise _error(500, "inference", "Inference failed.") from exc
            INFERENCE_SECONDS.labels(version).observe(time.perf_counter() - started)
    except Overloaded:
        INFERENCE_ERRORS.labels(version, "overloaded").inc()
        raise HTTPException(
            503, "The matcher is busy. Try again shortly.", headers={"Retry-After": "1"}
        ) from None
    return vector


@app.post("/embed")
async def embed(request: Request) -> dict:
    """The embedding of one image sent as the raw body (Content-Type image/jpeg, png or webp)."""
    _require_ready()
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in IMAGE_TYPES:
        raise _error(415, "unsupported_type", "Send a JPEG, PNG or WebP image as the body.")
    vector = await _embed(await _read_capped(request))
    return {
        "model": model.state.info["name"],
        "model_version": model.state.info["version"],
        "dim": int(vector.shape[0]),
        "embedding": vector.tolist(),
    }


@app.post("/similarity")
async def similarity(a: UploadFile, b: UploadFile) -> dict:
    """Cosine similarity of two images sent as multipart fields a and b; 1.0 is identical."""
    _require_ready()
    vectors = []
    for upload in (a, b):
        if upload.size is not None and upload.size > MAX_BYTES:
            raise _error(413, "too_large", "The image is too large.")
        vectors.append(await _embed(await upload.read()))
    return {
        "model": model.state.info["name"],
        "model_version": model.state.info["version"],
        "score": round(float(vectors[0] @ vectors[1]), 4),
    }
