"""Model lifecycle for the matcher.

The weights and manifest.json sit in their own image layer under MODEL_DIR
(see the Dockerfile and ADR-002). Loading checks the file against the
manifest's sha256, so a swapped or corrupt file never serves.
"""

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

from app.embedding import embed

log = logging.getLogger("waldo.matcher.model")

# The served model: dinov2-small-int8 1.1.0, promoted from the canary (ADR-011). The fp32
# dinov2-small 1.0.0 is still in the image under /models/dinov2-small for a rollback.
DEFAULT_DIR = "/models/dinov2-small-int8"


@dataclass
class ModelState:
    status: str = "loading"  # loading | ready | failed
    info: dict = field(default_factory=dict)
    error: str | None = None
    session: ort.InferenceSession | None = None
    preprocessing: dict = field(default_factory=dict)


state = ModelState()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def open_model(directory: Path) -> tuple[ort.InferenceSession, dict]:
    """The model in `directory`, checked against its manifest and warmed up.

    Shared with the evaluation (eval/evaluate.py), so the gate scores exactly what serves.
    """
    manifest = json.loads((directory / "manifest.json").read_text())
    weights = directory / manifest["file"]
    if _sha256(weights) != manifest["sha256"]:
        raise RuntimeError(f"{weights} does not match the sha256 in manifest.json")
    options = ort.SessionOptions()
    # One inference at a time per pod (see main.py), one core each: the pod's CPU limit.
    options.intra_op_num_threads = int(os.getenv("INFERENCE_THREADS", "1"))
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(weights), options, providers=["CPUExecutionProvider"])
    # The first run is slow while onnxruntime plans memory; do it before reporting ready.
    embed(session, Image.new("RGB", (224, 224)), manifest["preprocessing"])
    return session, manifest


def load_model() -> None:
    """Blocking load; runs in a worker thread so liveness answers meanwhile."""
    started = time.perf_counter()
    try:
        # Lets tests and the demo show readiness lagging behind liveness.
        time.sleep(float(os.getenv("MODEL_LOAD_DELAY", "0")))
        if os.getenv("MODEL_FAIL_LOAD") == "1":
            raise RuntimeError("model load failed (MODEL_FAIL_LOAD=1)")
        session, manifest = open_model(Path(os.getenv("MODEL_DIR", DEFAULT_DIR)))

        state.session = session
        state.preprocessing = manifest["preprocessing"]
        state.info = {
            "name": manifest["name"],
            "version": manifest["version"],
            "embedding_dim": manifest["embedding_dim"],
            "embedding": manifest["embedding"],
            "preprocessing": manifest["preprocessing"],
            "source": manifest["source"],
            "sha256": manifest["sha256"],
            "runtime": f"onnxruntime {ort.__version__}",
            "loaded_at": datetime.now(UTC).isoformat(),
            "load_seconds": round(time.perf_counter() - started, 3),
        }
        state.status = "ready"
        log.info(
            "model loaded",
            extra={"model": manifest["name"], "version": manifest["version"]},
        )
    except Exception as exc:
        state.status = "failed"
        state.error = str(exc)
        log.exception("model load failed")


def run(image: Image.Image) -> np.ndarray:
    """Embeds one decoded image with the loaded model."""
    if state.session is None:
        raise RuntimeError("model is not loaded")
    return embed(state.session, image, state.preprocessing)
