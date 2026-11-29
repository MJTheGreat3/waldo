"""Waldo worker entry point: RQ worker plus a health and metrics server."""

import logging
import os

from redis import Redis
from rq import Queue, SimpleWorker
from waldo_common.logs import setup_logging

from app.health import start_in_background
from app.metrics import register_queue_depth

SERVICE = "worker"


def main() -> None:
    setup_logging(SERVICE, os.getenv("LOG_LEVEL", "INFO"))
    log = logging.getLogger("waldo.worker")

    redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    names = [q.strip() for q in os.getenv("WORKER_QUEUES", "default").split(",") if q.strip()]
    queues = [Queue(name, connection=redis) for name in names]

    register_queue_depth(queues)
    start_in_background(redis, int(os.getenv("WORKER_HEALTH_PORT", "8002")))

    log.info(
        "worker starting",
        extra={"queues": names, "version": os.getenv("APP_VERSION", "dev")},
    )
    # SimpleWorker runs jobs in this process instead of forking one child per job,
    # so the job counters and timings reach /metrics. Jobs are short I/O calls;
    # if one crashes the process, Kubernetes restarts the pod.
    SimpleWorker(queues, connection=redis).work(with_scheduler=True)


if __name__ == "__main__":
    main()
