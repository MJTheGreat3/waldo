"""Job functions run by the worker.

The API enqueues these by dotted path, e.g. queue.enqueue("app.jobs.ping", ...).
"""

from app import matching
from app.metrics import instrumented


@instrumented
def ping(payload: dict | None = None) -> dict:
    """End-to-end check that the API can enqueue and the worker runs jobs."""
    return {"pong": True, "echo": payload or {}}


@instrumented
def fail(reason: str = "requested") -> None:
    """Always fails; used by tests and the failure-injection demo."""
    raise RuntimeError(f"job failed: {reason}")


@instrumented
def match_listing(listing_id: str) -> dict:
    """Embed a listing's photos and rank it against the other kind (app.matching)."""
    return matching.match_listing(listing_id)
