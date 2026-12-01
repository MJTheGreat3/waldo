"""Admin settings and roles (FR-026), against the in-memory backend."""

import uuid

import pytest

from tests.web import Browser, create, image_bytes

pytestmark = pytest.mark.usefixtures("backend")


@pytest.fixture
def admin(backend):
    a = Browser("admin", backend)
    backend.users.users[uuid.UUID(a.user_id)].role = "admin"
    return a


def values(page):
    return {i["key"]: (i["value"], i["changed"]) for i in page["items"]}


def test_defaults_then_a_change(admin, backend):
    page = admin.get("/admin/settings").json()
    assert values(page)["match_high"] == (0.75, False)
    assert values(page)["max_photos_per_listing"] == (5, False)
    r = admin.put("/admin/settings", {"values": {"match_high": 0.8, "max_photos_per_listing": 3}})
    assert r.status_code == 200, r.text
    assert values(r.json())["match_high"] == (0.8, True)
    assert backend.admin.values == {"match_high": 0.8, "max_photos_per_listing": 3}
    [event] = [a for a in backend.claims.audits if a.action == "settings.update"]
    assert event.details == {"match_high": {"from": 0.75, "to": 0.8},
                             "max_photos_per_listing": {"from": 5, "to": 3}}


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"match_high": 1.5}, 422),  # out of range
        ({"max_photos_per_listing": 2.5}, 422),  # not whole
        ({"colour": 1}, 422),  # unknown
        ({"match_medium": 0.8}, 422),  # medium above high
        ({"match_low": 0.7}, 422),  # low above medium
    ],
)
def test_bad_values_are_refused(admin, backend, change, status):
    assert admin.put("/admin/settings", {"values": change}).status_code == status
    assert backend.admin.values == {}


def test_upload_limits_apply_at_once(admin, alice, backend):
    admin.put("/admin/settings", {"values": {"max_photos_per_listing": 1, "max_photo_mb": 1}})
    listing = create(alice, photo=False)
    assert alice.upload(listing["id"]).status_code == 201
    second = alice.upload(listing["id"])
    assert (second.status_code, second.json()["detail"]) == (
        409, "A listing can have at most 1 photos",
    )
    other = create(alice, photo=False)
    big = image_bytes("PNG", size=(1500, 1500), mode="RGB", color=(1, 2, 3), compress_level=0)
    assert len(big) > 1024 * 1024
    assert alice.upload(other["id"], big, "big.png", "image/png").status_code == 413


def test_making_a_moderator(admin, alice, backend):
    found = admin.post("/admin/users/find", {"email": "ALICE@example.com"}).json()
    assert (found["id"], found["role"]) == (alice.user_id, "user")
    r = admin.post(f"/admin/users/{alice.user_id}/role", {"role": "moderator"})
    assert r.json()["role"] == "moderator"
    assert alice.get("/moderation/reports").status_code == 200  # at once, no new sign-in
    admin.post(f"/admin/users/{alice.user_id}/role", {"role": "user"})
    assert alice.get("/moderation/reports").status_code == 404
    assert [a.details for a in backend.claims.audits if a.action == "user.role"] == [
        {"from": "user", "to": "moderator"}, {"from": "moderator", "to": "user"},
    ]


def test_roles_admins_cannot_hand_out(admin, alice, backend):
    assert admin.post(f"/admin/users/{alice.user_id}/role", {"role": "admin"}).status_code == 422
    assert admin.post(f"/admin/users/{admin.user_id}/role", {"role": "user"}).status_code == 403
    other = Browser("otheradmin", backend)
    backend.users.users[uuid.UUID(other.user_id)].role = "admin"
    assert admin.post(f"/admin/users/{other.user_id}/role", {"role": "user"}).status_code == 403
    assert admin.post("/admin/users/find", {"email": "nobody@example.com"}).status_code == 404


def test_only_admins(alice, backend):
    mod = Browser("mod", backend)
    backend.users.users[uuid.UUID(mod.user_id)].role = "moderator"
    for who in (alice, mod):
        assert who.get("/admin/settings").status_code == 404
        assert who.put("/admin/settings", {"values": {"match_high": 0.9}}).status_code == 404
        assert who.post("/admin/users/find", {"email": "alice@example.com"}).status_code == 404
