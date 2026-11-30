"""Queues a matching job for the worker when a listing's matches may have changed.

The job (app.jobs.match_listing in services/worker) embeds the listing's photos
and ranks it against the other kind (ADR-007). It is idempotent, so queueing it
twice only does the work twice. Queueing never fails the request: matches
arriving late are better than an edit that errors (AC-04).
"""

import asyncio
import logging
import os
import uuid
from functools import lru_cache
from typing import Protocol

from redis import Redis
from rq import Queue, Retry

log = logging.getLogger("waldo.matching")

JOB = "app.jobs.match_listing"


class MatchQueue(Protocol):
    async def listing_changed(self, listing_id: uuid.UUID) -> None: ...


class RQMatchQueue:
    def __init__(self, redis_url: str, queue: str = "default"):
        # RQ needs the synchronous client; each enqueue runs on a worker thread.
        self.queue = Queue(queue, connection=Redis.from_url(redis_url, socket_timeout=2))

    async def listing_changed(self, listing_id: uuid.UUID) -> None:
        try:
            await asyncio.to_thread(
                self.queue.enqueue,
                JOB,
                str(listing_id),
                # The matcher or storage may be restarting; back off, then give up into
                # the failed registry, which the FailedJobs alert watches (NFR-006).
                retry=Retry(max=3, interval=[10, 60, 300]),
                job_timeout=300,
                result_ttl=3600,
                failure_ttl=7 * 24 * 3600,
            )
        except Exception:
            log.warning("could not queue matching", extra={"listing_id": str(listing_id)})


@lru_cache
def _default_queue() -> RQMatchQueue:
    return RQMatchQueue(os.getenv("REDIS_URL", "redis://localhost:6379/0"))


def get_match_queue() -> MatchQueue:
    """FastAPI dependency; tests override it with a list of queued ids."""
    return _default_queue()
