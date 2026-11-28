"""Job functions run by the worker.

The API enqueues these by dotted path, e.g. queue.enqueue("app.jobs.ping", ...).
P3 adds the matching jobs here.
"""

from app.metrics import instrumented


@instrumented
def ping(payload: dict | None = None) -> dict:
    """End-to-end check that the API can enqueue and the worker runs jobs."""
    return {"pong": True, "echo": payload or {}}


@instrumented
def fail(reason: str = "requested") -> None:
    """Always fails; used by tests and the failure-injection demo."""
    raise RuntimeError(f"job failed: {reason}")
