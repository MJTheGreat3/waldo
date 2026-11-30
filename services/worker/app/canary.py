"""Shadow calls to a canary matcher (ADR-011).

The worker embeds every photo with the stable matcher as before. For a share of them it
also sends the photo to the canary matcher, times the answer and compares it with the
stable embedding, then throws it away: nothing the canary returns is stored, and a
canary failure never fails the job. Grafana shows the canary's latency, errors and
agreement with the stable model, which is what a promotion is decided on.
"""

import logging
import math
import random
import time
import urllib.error
from collections.abc import Callable

from prometheus_client import Counter, Histogram

log = logging.getLogger("waldo.worker.canary")

CALLS = Counter(
    "worker_canary_embeds_total", "Shadow embeds sent to the canary matcher", ["result"]
)
SECONDS = Histogram(
    "worker_embed_seconds",
    "Time for one /embed call, seen from the worker",
    ["track"],
    buckets=(0.025, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4),
)
# Cosine between the stable and the canary embedding of the same photo, when they are the
# same size (the same architecture, as with a quantized model). 1.0 is identical.
AGREEMENT = Histogram(
    "worker_canary_agreement",
    "Cosine similarity between the stable and the canary embedding of one photo",
    buckets=(0.5, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999, 1.0),
)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Shadow:
    def __init__(self, matcher, share: float, chance: Callable[[], float] = random.random):
        self.matcher = matcher
        self.share = share
        self.chance = chance

    def compare(self, jpeg: bytes, stable: list[float]) -> None:
        """Maybe send the photo to the canary too. Never raises."""
        if self.share <= 0 or self.chance() >= self.share:
            return
        started = time.perf_counter()
        try:
            _, vector = self.matcher.embed(jpeg)
        except Exception as exc:  # a shadow call must never fail the job
            cause = getattr(exc, "__cause__", None)
            busy = isinstance(cause, urllib.error.HTTPError) and cause.code == 503
            CALLS.labels("busy" if busy else "error").inc()
            log.warning("canary embed failed", extra={"error": str(exc)})
            return
        SECONDS.labels("canary").observe(time.perf_counter() - started)
        CALLS.labels("ok").inc()
        if len(vector) == len(stable):
            AGREEMENT.observe(cosine(stable, vector))
