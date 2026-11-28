import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client():
    main.ready_checks.clear()
    return TestClient(main.app)


def test_live(client):
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ready_with_no_checks(client):
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {}}


def test_ready_fails_when_a_check_fails(client):
    async def down():
        return False

    async def broken():
        raise RuntimeError("boom")

    main.ready_checks.update(db=down, redis=broken)
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"] == {"db": False, "redis": False}


def test_request_id_is_echoed_or_generated(client):
    echoed = client.get("/health/live", headers={"x-request-id": "abc"})
    assert echoed.headers["x-request-id"] == "abc"
    assert len(client.get("/health/live").headers["x-request-id"]) == 32


def test_metrics_count_requests_by_route(client):
    client.get("/health/live")
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",route="/health/live",status="200"}' in body
    assert "http_request_duration_seconds_bucket" in body


def test_unknown_route_is_not_a_label(client):
    client.get("/no/such/thing/123")
    body = client.get("/metrics").text
    assert 'route="unmatched",status="404"' in body
    assert "/no/such/thing/123" not in body


def test_logs_are_json_with_request_id(client, capsys):
    main.setup_logging("api")
    client.get("/nope", headers={"x-request-id": "rid-1"})
    out = capsys.readouterr().out.splitlines()
    lines = [json.loads(line) for line in out if line.startswith("{")]
    entry = next(e for e in lines if e["msg"] == "request")
    assert entry["request_id"] == "rid-1"
    assert entry["status"] == 404
    assert entry["service"] == "api"
    logging.getLogger().handlers.clear()
