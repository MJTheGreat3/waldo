import time

import pytest
from fastapi.testclient import TestClient

from app import main, model


def wait_for(client, path, status, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(path)
        if r.status_code == status:
            return r
        time.sleep(0.02)
    raise AssertionError(f"{path} never returned {status}")


@pytest.fixture
def make_client(monkeypatch):
    def _make(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        model.state.status, model.state.info, model.state.error = "loading", {}, None
        return TestClient(main.app)

    return _make


def test_live_before_ready(make_client):
    with make_client(MODEL_LOAD_DELAY="0.5") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        assert client.get("/model-info").status_code == 503
        wait_for(client, "/ready", 200)


def test_model_info_after_load(make_client):
    with make_client(MODEL_NAME="stub", MODEL_VERSION="1.2.3", APP_VERSION="x") as client:
        info = wait_for(client, "/model-info", 200).json()
        assert info["name"] == "stub"
        assert info["version"] == "1.2.3"
        assert info["embedding_dim"] == 512
        assert info["preprocessing"]["resize"] == 224
        assert "loaded_at" in info


def test_failed_load_stays_not_ready(make_client):
    with make_client(MODEL_FAIL_LOAD="1") as client:
        r = wait_for(client, "/ready", 503)
        time.sleep(0.1)
        r = client.get("/ready")
        assert r.json()["status"] == "failed"
        assert "MODEL_FAIL_LOAD" in r.json()["error"]
        assert client.get("/health").status_code == 200


def test_metrics_expose_model_and_inference(make_client):
    with make_client(MODEL_VERSION="1.2.3") as client:
        wait_for(client, "/ready", 200)
        body = client.get("/metrics").text
        assert "matcher_model_ready 1.0" in body
        assert 'matcher_model_info{image_version=' in body
        assert "matcher_inference_duration_seconds" in body
        assert "matcher_inference_errors_total" in body
        assert 'route="/ready"' in body
