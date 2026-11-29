"""Worker metrics: job outcomes, durations, and queue depth read at scrape time."""

import functools
import logging
import time

from prometheus_client import REGISTRY, Counter, Histogram
from prometheus_client.core import GaugeMetricFamily

log = logging.getLogger("waldo.worker.jobs")

# The job function's name goes in `task`: Prometheus sets its own `job` label on
# every target, and a scraped `job` label would be renamed to `exported_job`.
JOBS = Counter("worker_jobs_total", "Jobs finished", ["task", "status"])
JOB_SECONDS = Histogram("worker_job_duration_seconds", "Job run time", ["task"])


def instrumented(func):
    """Count, time and log every run of a job function."""
    name = func.__name__

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        status = "failed"
        try:
            result = func(*args, **kwargs)
            status = "succeeded"
            return result
        finally:
            elapsed = time.perf_counter() - start
            JOBS.labels(name, status).inc()
            JOB_SECONDS.labels(name).observe(elapsed)
            log.info(
                "job finished",
                extra={"job": name, "status": status, "duration_ms": round(elapsed * 1000, 1)},
            )

    return wrapper


class QueueDepthCollector:
    """Reports how many jobs are waiting in each queue, asked from Redis on every scrape."""

    def __init__(self, queues):
        self.queues = queues

    def collect(self):
        depth = GaugeMetricFamily("worker_queue_depth", "Jobs waiting", labels=["queue"])
        failed = GaugeMetricFamily(
            "worker_failed_jobs", "Jobs in the failed registry", labels=["queue"]
        )
        for q in self.queues:
            try:
                depth.add_metric([q.name], q.count)
                failed.add_metric([q.name], q.failed_job_registry.count)
            except Exception:
                log.warning("could not read queue depth", extra={"queue": q.name})
        yield depth
        yield failed


def register_queue_depth(queues) -> QueueDepthCollector:
    collector = QueueDepthCollector(queues)
    REGISTRY.register(collector)
    return collector
