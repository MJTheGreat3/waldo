"""Load shedding: a bounded queue in front of the model (app.admission), and the
endpoint behaviour under saturation."""

import asyncio
import threading
import time
from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main, model
from app.admission import Admission, Overloaded


def run(coro):
    return asyncio.run(coro)


def test_admits_up_to_the_queue_then_refuses():
    async def scenario():
        gate = Admission(concurrency=1, max_waiting=2)
        release = asyncio.Event()
        results = []

        async def request(name):
            try:
                async with gate.slot():
                    results.append(f"{name} ran")
                    await release.wait()
            except Overloaded:
                results.append(f"{name} refused")

        tasks = [asyncio.create_task(request(n)) for n in "abcde"]
        await asyncio.sleep(0.05)
        # a holds the slot, b and c wait, d and e are turned away at once.
        assert gate.waiting == 2
        assert results == ["a ran", "d refused", "e refused"]
        release.set()
        await asyncio.gather(*tasks)
        return results

    assert run(scenario()) == ["a ran", "d refused", "e refused", "b ran", "c ran"]


def test_an_idle_gate_never_refuses_even_with_a_zero_queue():
    async def scenario():
        gate = Admission(concurrency=1, max_waiting=0)
        async with gate.slot():
            pass
        async with gate.slot():
            pass
        return gate.waiting

    assert run(scenario()) == 0


def test_the_slot_is_released_when_the_work_fails():
    async def scenario():
        gate = Admission(concurrency=1, max_waiting=0)
        with pytest.raises(ValueError):
            async with gate.slot():
                raise ValueError
        async with gate.slot():
            return "admitted again"

    assert run(scenario()) == "admitted again"


def slow_inference(image):
    time.sleep(0.4)
    return np.ones(3, dtype=np.float32)


@pytest.fixture
def slow_matcher(monkeypatch):
    """A ready matcher whose inference takes 0.4 s, with room for one waiting request.

    The client runs inside `with`, so every request shares one event loop, as under
    uvicorn; the model loader is replaced so the real model never loads.
    """
    monkeypatch.setattr(model, "load_model", lambda: None)
    monkeypatch.setattr(model.state, "status", "ready")
    monkeypatch.setattr(model.state, "info", {"name": "test", "version": "test-1"})
    monkeypatch.setattr(model, "run", slow_inference)
    monkeypatch.setattr(main, "admission", Admission(concurrency=1, max_waiting=1))
    with TestClient(main.app) as client:
        yield client


def jpeg() -> bytes:
    out = BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(out, "JPEG")
    return out.getvalue()


def test_a_saturated_matcher_sheds_load_and_stays_ready(slow_matcher):
    statuses, retry_after = [], []

    def call():
        r = slow_matcher.post("/embed", content=jpeg(), headers={"Content-Type": "image/jpeg"})
        statuses.append(r.status_code)
        if r.status_code == 503:
            retry_after.append(r.headers.get("retry-after"))

    threads = [threading.Thread(target=call) for _ in range(6)]
    for t in threads:
        t.start()
    time.sleep(0.15)
    # The probes answer straight away while the model is busy.
    started = time.perf_counter()
    assert slow_matcher.get("/ready").status_code == 200
    assert slow_matcher.get("/health").status_code == 200
    assert time.perf_counter() - started < 0.2
    for t in threads:
        t.join()

    # One running and one waiting got through; the rest were refused at once.
    assert sorted(statuses).count(200) == 2
    assert statuses.count(503) == 4
    assert retry_after == ["1"] * 4
    body = slow_matcher.get("/metrics").text
    assert 'matcher_inference_errors_total{model_version="test-1",reason="overloaded"} 4.0' in body
    assert "matcher_inference_queue 0.0" in body
