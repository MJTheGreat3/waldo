"""Admission control for inference: a bounded queue in front of the model.

The pod has one core and runs one inference at a time (about 150 ms each). Requests
beyond that wait for the slot. Without a bound they pile up behind the one core: each
waits longer, the pod's CPU stays pinned, and its own probes and health checks get slow
enough to look unready to Kubernetes. With a bound, a request that would wait behind
more than `max_waiting` others is turned away at once with 503 and Retry-After, so the
caller (the worker's retry, a load balancer, another pod) tries again later, and the
queue never grows past a fraction of a second of work.
"""

import asyncio
from contextlib import asynccontextmanager


class Overloaded(Exception):
    """The queue is full; the request was not admitted."""


class Admission:
    def __init__(self, concurrency: int, max_waiting: int):
        self._slots = asyncio.Semaphore(concurrency)
        self.max_waiting = max_waiting
        self.waiting = 0

    @asynccontextmanager
    async def slot(self):
        """Holds an inference slot for the body of the `async with`, or raises Overloaded."""
        if self.waiting >= self.max_waiting and self._slots.locked():
            raise Overloaded
        self.waiting += 1
        try:
            await self._slots.acquire()
        finally:
            self.waiting -= 1
        try:
            yield
        finally:
            self._slots.release()
