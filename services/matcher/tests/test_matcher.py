import json
import shutil
import time
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageEnhance

from app import main, model

IMAGES = Path(__file__).parent / "images"


def wait_for(client, path, status, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(path)
        if r.status_code == status:
            return r
        time.sleep(0.02)
    raise AssertionError(f"{path} never returned {status}")


def reset():
    model.state.status, model.state.info, model.state.error = "loading", {}, None
    model.state.session = None


@pytest.fixture
def make_client(monkeypatch):
    def _make(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        reset()
        return TestClient(main.app)

    return _make


@pytest.fixture(scope="module")
def client():
    """One client with the real model loaded, shared by the inference tests."""
    reset()
    with TestClient(main.app) as c:
        wait_for(c, "/ready", 200)
        yield c


def jpeg(image: Image.Image, quality=90) -> bytes:
    out = BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def photo(name: str) -> Image.Image:
    return Image.open(IMAGES / f"{name}.jpg").convert("RGB")


def embed(client, data: bytes, content_type="image/jpeg"):
    return client.post("/embed", content=data, headers={"Content-Type": content_type})


def vector(client, image: Image.Image) -> list[float]:
    r = embed(client, jpeg(image))
    assert r.status_code == 200, r.text
    return r.json()["embedding"]


def cosine(a, b) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


# Lifecycle


def test_live_before_ready(make_client):
    with make_client(MODEL_LOAD_DELAY="0.5") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        assert client.get("/model-info").status_code == 503
        assert embed(client, jpeg(photo("coffee"))).status_code == 503
        wait_for(client, "/ready", 200)


def test_model_info_after_load(make_client):
    with make_client() as client:
        info = wait_for(client, "/model-info", 200).json()
    manifest = json.loads((Path(model.DEFAULT_DIR) / "manifest.json").read_text())
    assert info["name"] == "dinov2-small-int8"
    assert info["version"] == manifest["version"]
    assert info["embedding_dim"] == 384
    assert info["preprocessing"]["center_crop"] == 224
    assert info["source"]["licence"] == "Apache-2.0"
    assert info["sha256"] == manifest["sha256"]
    assert "image_version" in info
    assert info["runtime"].startswith("onnxruntime ")
    assert "loaded_at" in info


def test_failed_load_stays_not_ready(make_client):
    with make_client(MODEL_FAIL_LOAD="1") as client:
        r = wait_for(client, "/ready", 503)
        time.sleep(0.1)
        r = client.get("/ready")
        assert r.json()["status"] == "failed"
        assert "MODEL_FAIL_LOAD" in r.json()["error"]
        assert client.get("/health").status_code == 200


def test_refuses_weights_that_do_not_match_the_manifest(make_client, tmp_path):
    shutil.copy(Path(model.DEFAULT_DIR) / "manifest.json", tmp_path / "manifest.json")
    (tmp_path / "model.onnx").write_bytes(b"not the model")
    with make_client(MODEL_DIR=str(tmp_path)) as client:
        deadline = time.monotonic() + 5
        while model.state.status == "loading" and time.monotonic() < deadline:
            time.sleep(0.02)
        r = client.get("/ready")
    assert r.status_code == 503
    assert "sha256" in r.json()["error"]


# Embeddings


def test_embedding_is_a_unit_vector(client):
    body = embed(client, jpeg(photo("coffee"))).json()
    assert body["model"] == "dinov2-small-int8"
    assert body["dim"] == 384 == len(body["embedding"])
    assert abs(cosine(body["embedding"], body["embedding"]) - 1) < 1e-4


def test_same_bytes_give_the_same_embedding(client):
    data = jpeg(photo("rocket"))
    assert embed(client, data).json()["embedding"] == embed(client, data).json()["embedding"]


def other_photos_of(image: Image.Image) -> dict[str, Image.Image]:
    """The same object photographed again: closer, darker, tilted, or on a worse camera."""
    w, h = image.size
    return {
        "closer": image.crop((w // 8, h // 8, w * 7 // 8, h * 7 // 8)),
        "darker": ImageEnhance.Brightness(image).enhance(0.6),
        "tilted": image.rotate(15, expand=True, fillcolor=(255, 255, 255)),
        "low quality": Image.open(BytesIO(jpeg(image.resize((w // 2, h // 2)), quality=50))),
    }


@pytest.mark.parametrize("name", ["chelsea", "coffee", "rocket"])
def test_another_photo_of_the_same_thing_scores_high(client, name):
    original = vector(client, photo(name))
    for change, image in other_photos_of(photo(name)).items():
        assert cosine(original, vector(client, image)) > 0.75, change


def test_different_things_score_low(client):
    vectors = {name: vector(client, photo(name)) for name in ["chelsea", "coffee", "rocket"]}
    for a, b in [("chelsea", "coffee"), ("chelsea", "rocket"), ("coffee", "rocket")]:
        assert cosine(vectors[a], vectors[b]) < 0.35, (a, b)


def test_each_photo_ranks_its_own_variants_first(client):
    names = ["chelsea", "coffee", "rocket"]
    originals = {name: vector(client, photo(name)) for name in names}
    for name in names:
        for image in other_photos_of(photo(name)).values():
            v = vector(client, image)
            assert max(names, key=lambda n: cosine(originals[n], v)) == name


def test_reads_the_orientation_tag(client):
    upright = photo("coffee")
    # Stored sideways with a tag saying "rotate 90° clockwise to view", like a phone photo.
    sideways = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6
    out = BytesIO()
    sideways.save(out, "JPEG", quality=95, exif=exif)
    assert cosine(vector(client, upright), embed(client, out.getvalue()).json()["embedding"]) > 0.97


def test_accepts_png_with_transparency_and_webp(client):
    rgba = photo("chelsea").convert("RGBA")
    for fmt, content_type in [("PNG", "image/png"), ("WEBP", "image/webp")]:
        out = BytesIO()
        rgba.save(out, fmt)
        assert embed(client, out.getvalue(), content_type).status_code == 200, fmt


def test_similarity_endpoint(client):
    coffee = jpeg(photo("coffee"))
    files = {"a": ("a.jpg", coffee, "image/jpeg"), "b": ("b.jpg", coffee, "image/jpeg")}
    assert client.post("/similarity", files=files).json()["score"] > 0.999
    files["b"] = ("b.jpg", jpeg(photo("rocket")), "image/jpeg")
    assert client.post("/similarity", files=files).json()["score"] < 0.35


# Input validation


def test_refuses_other_content_types(client):
    assert embed(client, b"hello", "text/plain").status_code == 415
    assert embed(client, jpeg(photo("coffee")), "application/octet-stream").status_code == 415


def test_refuses_bytes_that_are_not_an_image(client):
    r = embed(client, b"definitely not a jpeg")
    assert r.status_code == 422
    assert r.json()["detail"] == "Not an image."


def test_refuses_a_truncated_image(client):
    data = jpeg(photo("coffee"))
    assert embed(client, data[: len(data) // 2]).status_code == 422


def test_refuses_other_image_formats(client):
    out = BytesIO()
    photo("coffee").save(out, "BMP")
    r = embed(client, out.getvalue())
    assert r.status_code == 422
    assert "BMP" in r.json()["detail"]


def test_refuses_too_many_pixels(client, monkeypatch):
    monkeypatch.setattr("app.embedding.MAX_PIXELS", 100 * 100)
    r = embed(client, jpeg(photo("coffee")))
    assert r.status_code == 422
    assert "pixels" in r.json()["detail"]


def test_refuses_a_body_over_the_limit(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 1000)
    assert embed(client, jpeg(photo("coffee"))).status_code == 413


# Metrics


def test_metrics_record_inference_and_errors(client):
    embed(client, jpeg(photo("coffee")))
    embed(client, b"nope")
    body = client.get("/metrics").text
    assert "matcher_model_ready 1.0" in body
    assert 'matcher_model_info{image_version=' in body
    assert 'matcher_inference_duration_seconds_count{model_version="1.1.0"}' in body
    assert 'matcher_inference_errors_total{model_version="1.1.0",reason="bad_image"}' in body
    assert 'route="/embed"' in body
