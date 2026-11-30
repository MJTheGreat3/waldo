import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from waldo_common.http import instrument


@pytest.fixture
def client():
    app = FastAPI()
    instrument(app, quiet=("/health", "/metrics"))

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/items/{item_id}")
    async def item(item_id: int):
        return {"id": item_id}

    return TestClient(app)


def test_request_id_is_echoed_or_generated(client):
    assert client.get("/health", headers={"x-request-id": "abc"}).headers["x-request-id"] == "abc"
    assert len(client.get("/health").headers["x-request-id"]) == 32


def test_metrics_use_route_template_not_raw_path(client):
    client.get("/items/41")
    client.get("/items/42")
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",route="/items/{item_id}",status="200"}' in body
    assert "/items/42" not in body


def test_unmatched_paths_share_one_label(client):
    client.get("/nope/1")
    assert 'route="unmatched",status="404"' in client.get("/metrics").text


def test_quiet_routes_are_not_logged(client, caplog):
    caplog.set_level("INFO", logger="waldo.http")
    client.get("/health")
    client.get("/items/1")
    paths = [r.path for r in caplog.records if r.name == "waldo.http"]
    assert paths == ["/items/1"]


def test_request_log_has_the_route_template(client, caplog):
    caplog.set_level("INFO", logger="waldo.http")
    client.get("/items/42")
    (record,) = [r for r in caplog.records if r.name == "waldo.http"]
    assert record.path == "/items/42"
    assert record.route == "/items/{item_id}"
