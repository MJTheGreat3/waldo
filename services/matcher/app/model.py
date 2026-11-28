"""Model lifecycle for the matcher.

P1 loads a stub so probes, model info and metrics can be wired up end to end.
P3 replaces load_model() with the ONNX embedding model (ADR-002, ADR-007).
"""

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

log = logging.getLogger("waldo.matcher.model")


@dataclass
class ModelState:
    status: str = "loading"  # loading | ready | failed
    info: dict = field(default_factory=dict)
    error: str | None = None


state = ModelState()


def model_config() -> dict:
    return {
        "name": os.getenv("MODEL_NAME", "stub"),
        "version": os.getenv("MODEL_VERSION", "0.0.0"),
        "embedding_dim": int(os.getenv("MODEL_EMBEDDING_DIM", "512")),
        "preprocessing": {
            "resize": int(os.getenv("MODEL_INPUT_SIZE", "224")),
            "normalize": "imagenet",
        },
    }


def load_model() -> None:
    """Blocking load; runs in a worker thread so liveness answers meanwhile."""
    started = time.perf_counter()
    try:
        config = model_config()
        # Lets tests and the demo show readiness lagging behind liveness.
        time.sleep(float(os.getenv("MODEL_LOAD_DELAY", "0")))
        if os.getenv("MODEL_FAIL_LOAD") == "1":
            raise RuntimeError("model load failed (MODEL_FAIL_LOAD=1)")
        state.info = {
            **config,
            "loaded_at": datetime.now(UTC).isoformat(),
            "load_seconds": round(time.perf_counter() - started, 3),
        }
        state.status = "ready"
        log.info("model loaded", extra={"model": config["name"], "version": config["version"]})
    except Exception as exc:
        state.status = "failed"
        state.error = str(exc)
        log.exception("model load failed")
