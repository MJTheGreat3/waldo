import json
import urllib.error
import urllib.request

import fakeredis
import pytest
from prometheus_client import REGISTRY
from rq import Queue, SimpleWorker

from app.health import start_in_background
from app.metrics import register_queue_depth


@pytest.fixture
def server():
    return fakeredis.FakeServer()


@pytest.fixture
def redis(server):
    return fakeredis.FakeStrictRedis(server=server)


@pytest.fixture
def queue(redis):
    return Queue("default", connection=redis)


def sample(name, labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


def run_burst(queue):
    SimpleWorker([queue], connection=queue.connection).work(burst=True)


def test_ping_job_runs_and_is_counted(queue):
    before = sample("worker_jobs_total", {"task": "ping", "status": "succeeded"})
    job = queue.enqueue("app.jobs.ping", {"n": 1})
    run_burst(queue)
    job.refresh()
    assert job.get_status() == "finished"
    assert job.return_value() == {"pong": True, "echo": {"n": 1}}
    assert sample("worker_jobs_total", {"task": "ping", "status": "succeeded"}) == before + 1
    assert sample("worker_job_duration_seconds_count", {"task": "ping"}) >= 1


def test_failed_job_is_counted_and_kept(queue):
    before = sample("worker_jobs_total", {"task": "fail", "status": "failed"})
    job = queue.enqueue("app.jobs.fail", "test")
    run_burst(queue)
    job.refresh()
    assert job.get_status() == "failed"
    assert sample("worker_jobs_total", {"task": "fail", "status": "failed"}) == before + 1
    assert queue.failed_job_registry.count == 1


def test_queue_depth_is_read_at_scrape(queue):
    collector = register_queue_depth([queue])
    try:
        queue.enqueue("app.jobs.ping")
        queue.enqueue("app.jobs.ping")
        assert sample("worker_queue_depth", {"queue": "default"}) == 2
        run_burst(queue)
        assert sample("worker_queue_depth", {"queue": "default"}) == 0
    finally:
        REGISTRY.unregister(collector)


def get(port, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_health_follows_redis(redis, server):
    http = start_in_background(redis, 0)
    port = http.server_address[1]
    try:
        status, body = get(port, "/health")
        assert status == 200 and json.loads(body)["redis"] is True

        server.connected = False  # simulate Redis going away
        status, body = get(port, "/health")
        assert status == 503 and json.loads(body)["redis"] is False

        status, body = get(port, "/metrics")
        assert status == 200 and "worker_jobs_total" in body
        assert get(port, "/nope")[0] == 404
    finally:
        http.shutdown()
