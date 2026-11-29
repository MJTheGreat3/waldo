"""Photo upload, delete and serving against the in-memory backend."""

import dataclasses
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.photos import images
from app.photos.storage import full_key, thumb_key
from tests.web import create, image_bytes

pytestmark = pytest.mark.usefixtures("backend")


def draft(browser):
    return create(browser, photo=False)["id"]


def upload(browser, listing_id, **kwargs):
    r = browser.upload(listing_id, **kwargs)
    assert r.status_code == 201, r.text
    return r.json()


def visitor():
    return TestClient(main.app)


# Uploading


def test_upload_stores_a_clean_jpeg_and_a_thumbnail(alice, backend):
    listing_id = draft(alice)
    photo = upload(alice, listing_id, data=image_bytes("PNG", size=(3200, 1600)))
    assert (photo["width"], photo["height"]) == (1600, 800)
    assert photo["url"] == f"/photos/{photo['id']}"
    assert photo["thumb_url"] == f"/photos/{photo['id']}/thumb"
    stored = backend.store.objects
    assert set(stored) == {f"photos/{photo['id']}/full.jpg", f"photos/{photo['id']}/thumb.jpg"}
    assert Image.open(io.BytesIO(stored[f"photos/{photo['id']}/full.jpg"])).format == "JPEG"
    listing = alice.get(f"/listings/{listing_id}").json()
    assert [p["id"] for p in listing["photos"]] == [photo["id"]]


def test_the_file_name_and_content_type_are_ignored(alice, backend):
    listing_id = draft(alice)
    photo = upload(alice, listing_id, filename="../../etc/passwd.html",
                   content_type="text/html")
    assert all(key.startswith(f"photos/{photo['id']}/") for key in backend.store.objects)
    r = alice.upload(listing_id, data=b"<script>alert(1)</script>", filename="cat.jpg",
                     content_type="image/jpeg")
    assert r.status_code == 415
    assert r.json()["detail"] == images.NOT_AN_IMAGE


def test_upload_needs_a_session_and_the_csrf_token(alice):
    listing_id = draft(alice)
    files = {"file": ("p.jpg", image_bytes(), "image/jpeg")}
    assert visitor().post(f"/listings/{listing_id}/photos", files=files).status_code == 401
    assert alice.client.post(f"/listings/{listing_id}/photos", files=files).status_code == 403


def test_upload_needs_a_file(alice):
    r = alice.client.post(f"/listings/{draft(alice)}/photos", headers={"X-CSRF-Token": alice.csrf})
    assert r.status_code == 422


def test_others_cannot_add_photos(alice, bob, backend):
    listing_id = draft(alice)
    assert bob.upload(listing_id).status_code == 404
    assert alice.upload("00000000-0000-0000-0000-000000000000").status_code == 404
    assert backend.store.objects == {}


def test_too_big_files_are_refused_before_decoding(alice, backend):
    backend.settings = dataclasses.replace(backend.settings, max_photo_bytes=1024 * 1024)
    listing_id = draft(alice)
    r = alice.upload(listing_id, data=b"\xff" * (1024 * 1024 + 1))
    assert r.status_code == 413
    assert r.json()["detail"] == "The photo is too big. Use one under 1 MB."
    assert backend.store.objects == {}


def test_damaged_images_are_unprocessable(alice, backend):
    data = image_bytes()
    r = alice.upload(draft(alice), data=data[: len(data) // 2])
    assert r.status_code == 422
    assert r.json()["detail"] == images.DAMAGED


def test_bad_images_are_refused_with_the_reason(alice, backend):
    r = alice.upload(draft(alice), data=image_bytes(size=(50, 50)))
    assert r.status_code == 422
    assert r.json()["detail"] == images.TOO_SMALL
    assert backend.store.objects == {}


def test_at_most_five_photos(alice, backend):
    listing_id = draft(alice)
    for _ in range(5):
        upload(alice, listing_id)
    r = alice.upload(listing_id)
    assert r.status_code == 409
    assert r.json()["detail"] == "A listing can have at most 5 photos"
    assert len(backend.store.objects) == 10


@pytest.mark.parametrize("ending", ["withdraw"])
def test_closed_listings_take_no_photos(alice, ending):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/{ending}")
    r = alice.upload(listing["id"])
    assert r.status_code == 409
    assert r.json()["detail"] == "Photos can't be changed on a listing that is closed"


def test_active_listings_take_more_photos(alice):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/publish")
    upload(alice, listing["id"])
    assert len(alice.get(f"/listings/{listing['id']}").json()["photos"]) == 2


def test_uploads_are_rate_limited_per_user(alice, bob, backend):
    backend.settings = dataclasses.replace(backend.settings, photo_uploads_per_hour=2)
    listing_id = draft(alice)
    upload(alice, listing_id)
    # A refused upload still counts: retrying junk is not free.
    assert alice.upload(listing_id, data=b"junk").status_code == 415
    r = alice.upload(listing_id)
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= 3600
    upload(bob, draft(bob))


def test_storage_down_is_a_503_and_leaves_no_row(alice, backend):
    listing_id = draft(alice)
    backend.store.broken = True
    r = alice.upload(listing_id)
    assert r.status_code == 503
    assert r.json()["detail"] == "Photo storage is unavailable. Try again shortly."
    assert backend.photos.photos == {}


def test_a_failed_row_insert_removes_the_objects(alice, backend, monkeypatch):
    listing_id = draft(alice)

    async def broken_add(*args):
        raise RuntimeError("database went away")

    monkeypatch.setattr(backend.photos, "add", broken_add)
    client = TestClient(main.app, raise_server_exceptions=False, cookies=alice.client.cookies)
    r = client.post(f"/listings/{listing_id}/photos",
                    files={"file": ("p.jpg", image_bytes(), "image/jpeg")},
                    headers={"X-CSRF-Token": alice.csrf})
    assert r.status_code == 500
    assert backend.store.objects == {}


# Publishing


def test_upload_then_publish(alice):
    listing_id = draft(alice)
    assert alice.post(f"/listings/{listing_id}/publish").status_code == 409
    upload(alice, listing_id)
    assert alice.post(f"/listings/{listing_id}/publish").json()["status"] == "active"


# Deleting


def test_owner_deletes_a_photo_and_its_objects(alice, backend):
    listing_id = draft(alice)
    first, second = upload(alice, listing_id), upload(alice, listing_id)
    assert alice.delete(f"/listings/{listing_id}/photos/{first['id']}").status_code == 204
    photos = alice.get(f"/listings/{listing_id}").json()["photos"]
    assert [p["id"] for p in photos] == [second["id"]]
    assert set(backend.store.objects) == {
        f"photos/{second['id']}/full.jpg", f"photos/{second['id']}/thumb.jpg"
    }


def test_a_draft_may_lose_its_last_photo(alice):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    assert alice.delete(f"/listings/{listing_id}/photos/{photo['id']}").status_code == 204


def test_a_published_listing_keeps_at_least_one_photo(alice):
    listing_id = draft(alice)
    first, second = upload(alice, listing_id), upload(alice, listing_id)
    alice.post(f"/listings/{listing_id}/publish")
    assert alice.delete(f"/listings/{listing_id}/photos/{first['id']}").status_code == 204
    r = alice.delete(f"/listings/{listing_id}/photos/{second['id']}")
    assert r.status_code == 409
    assert r.json()["detail"] == "A published listing needs at least one photo"


def test_closed_listings_keep_their_photos(alice):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    alice.post(f"/listings/{listing_id}/withdraw")
    assert alice.delete(f"/listings/{listing_id}/photos/{photo['id']}").status_code == 409


def test_delete_checks_owner_listing_and_csrf(alice, bob):
    listing_id, other_id = draft(alice), draft(alice)
    photo = upload(alice, listing_id)
    path = f"/listings/{listing_id}/photos/{photo['id']}"
    assert bob.delete(path).status_code == 404
    assert alice.delete(f"/listings/{other_id}/photos/{photo['id']}").status_code == 404
    assert alice.client.delete(path).status_code == 403
    assert alice.delete(f"/listings/{listing_id}/photos/{other_id}").status_code == 404
    assert len(alice.get(f"/listings/{listing_id}").json()["photos"]) == 1


def test_delete_succeeds_even_if_storage_is_down(alice, backend):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    backend.store.broken = True
    assert alice.delete(f"/listings/{listing_id}/photos/{photo['id']}").status_code == 204
    assert backend.photos.photos == {}


# Serving


def test_drafts_photos_are_only_for_the_owner(alice, bob):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    for path in (photo["url"], photo["thumb_url"]):
        assert alice.get(path).status_code == 200
        assert bob.get(path).status_code == 404
        assert visitor().get(path).status_code == 404


def test_published_photos_are_public_with_safe_headers(alice, backend):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    alice.post(f"/listings/{listing_id}/publish")
    r = visitor().get(photo["url"])
    assert r.status_code == 200
    assert r.content == backend.store.objects[full_key(photo["id"])]
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "private, max-age=3600"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"] == "inline"
    thumb = visitor().get(photo["thumb_url"])
    assert thumb.content == backend.store.objects[thumb_key(photo["id"])]
    assert Image.open(io.BytesIO(thumb.content)).size == (400, 300)


def test_withdrawn_listings_hide_their_photos(alice):
    listing_id = draft(alice)
    photo = upload(alice, listing_id)
    alice.post(f"/listings/{listing_id}/publish")
    alice.post(f"/listings/{listing_id}/withdraw")
    assert visitor().get(photo["url"]).status_code == 404
    assert alice.get(photo["url"]).status_code == 200


def test_unknown_photos(alice):
    assert alice.get("/photos/00000000-0000-0000-0000-000000000000").status_code == 404
    assert alice.get("/photos/not-a-uuid").status_code == 422


def test_missing_object_is_a_404(alice, backend):
    photo = upload(alice, draft(alice))
    backend.store.objects.clear()
    assert alice.get(photo["url"]).status_code == 404


def test_serving_with_storage_down_is_a_503(alice, backend):
    photo = upload(alice, draft(alice))
    backend.store.broken = True
    assert alice.get(photo["url"]).status_code == 503
