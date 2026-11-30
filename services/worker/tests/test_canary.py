import io
import urllib.error

import pytest
from prometheus_client import REGISTRY

from app.canary import Shadow, cosine
from app.matching import MatcherUnavailable


def sample(name, labels=None):
    return REGISTRY.get_sample_value(name, labels or {}) or 0.0


class FakeCanary:
    def __init__(self, vector=None, error=None):
        self.vector, self.error, self.calls = vector, error, 0

    def embed(self, jpeg):
        self.calls += 1
        if self.error:
            raise self.error
        return "canary-1", self.vector


def always(canary):
    """A shadow that sends every embed to `canary`."""
    return Shadow(canary, share=1, chance=lambda: 0.0)


def test_cosine():
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([0, 0], [1, 0]) == 0.0


def test_only_the_configured_share_is_shadowed():
    canary = FakeCanary(vector=[1.0, 0.0])
    rolls = iter([0.1, 0.3, 0.6, 0.24])
    shadow = Shadow(canary, share=0.25, chance=lambda: next(rolls))
    for _ in range(4):
        shadow.compare(b"jpeg", [1.0, 0.0])
    assert canary.calls == 2  # 0.1 and 0.24 are under 0.25


def test_a_share_of_zero_never_calls():
    canary = FakeCanary(vector=[1.0])
    Shadow(canary, share=0, chance=lambda: 0.0).compare(b"jpeg", [1.0])
    assert canary.calls == 0


def test_records_latency_and_agreement():
    ok = sample("worker_canary_embeds_total", {"result": "ok"})
    seen = sample("worker_canary_agreement_count")
    high = sample("worker_canary_agreement_bucket", {"le": "0.999"})
    always(FakeCanary(vector=[0.6, 0.8])).compare(b"jpeg", [0.6, 0.8])
    assert sample("worker_canary_embeds_total", {"result": "ok"}) == ok + 1
    assert sample("worker_canary_agreement_count") == seen + 1
    # Identical vectors: cosine 1.0, above the 0.999 bucket.
    assert sample("worker_canary_agreement_bucket", {"le": "0.999"}) == high
    assert sample("worker_embed_seconds_count", {"track": "canary"}) >= 1


def test_a_different_size_is_timed_but_not_compared():
    seen = sample("worker_canary_agreement_count")
    always(FakeCanary(vector=[1.0, 0.0, 0.0])).compare(b"j", [1.0, 0.0])
    assert sample("worker_canary_agreement_count") == seen


def test_failures_are_counted_and_never_raised():
    busy_before = sample("worker_canary_embeds_total", {"result": "busy"})
    error_before = sample("worker_canary_embeds_total", {"result": "error"})
    http_503 = urllib.error.HTTPError("http://canary/embed", 503, "busy", {}, io.BytesIO())
    busy = MatcherUnavailable("matcher: 503")
    busy.__cause__ = http_503
    always(FakeCanary(error=busy)).compare(b"j", [1.0])
    always(FakeCanary(error=MatcherUnavailable("down"))).compare(b"j", [1.0])
    always(FakeCanary(error=ValueError("bad json"))).compare(b"j", [1.0])
    assert sample("worker_canary_embeds_total", {"result": "busy"}) == busy_before + 1
    assert sample("worker_canary_embeds_total", {"result": "error"}) == error_before + 2
