"""Profile, password change and account deletion against the in-memory backend."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.photos.storage import full_key, thumb_key
from tests.web import Browser, create

pytestmark = pytest.mark.usefixtures("backend")

PASSWORD = "correct horse battery"
NEW = "a brand new passphrase"


def login(email, password):
    return TestClient(main.app).post("/auth/login", json={"email": email, "password": password})


def change_password(browser, current, new):
    return browser.post("/auth/password", {"current_password": current, "new_password": new})


def delete_as_anonymous():
    return TestClient(main.app).request("DELETE", "/auth/me", json={"password": PASSWORD})


def second_browser(backend, user: Browser) -> Browser:
    """Another device signed in as the same user."""
    other = Browser.__new__(Browser)
    other.backend = backend
    other.client = TestClient(main.app)
    r = other.client.post("/auth/login", json={"email": user_email(user), "password": PASSWORD})
    assert r.status_code == 200, r.text
    other.user_id = r.json()["user"]["id"]
    other.csrf = r.json()["csrf_token"]
    return other


def user_email(browser: Browser) -> str:
    return browser.get("/auth/me").json()["user"]["email"]


def signed_in(browser: Browser) -> bool:
    return browser.get("/auth/me").status_code == 200


# Profile


def test_change_display_name(alice):
    r = alice.patch("/auth/me", {"display_name": "  Alice Liddell  "})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["display_name"] == "Alice Liddell"
    assert alice.get("/auth/me").json()["user"]["display_name"] == "Alice Liddell"


@pytest.mark.parametrize("name", ["", "   ", "x" * 61])
def test_display_name_rules(alice, name):
    assert alice.patch("/auth/me", {"display_name": name}).status_code == 422


def test_profile_needs_session_and_csrf(alice):
    assert TestClient(main.app).patch("/auth/me", json={"display_name": "X"}).status_code == 401
    assert alice.client.patch("/auth/me", json={"display_name": "X"}).status_code == 403


def test_email_and_role_cannot_be_changed_here(alice):
    body = {"display_name": "Alice", "email": "x@example.com", "role": "admin"}
    r = alice.patch("/auth/me", body)
    assert r.status_code == 200
    assert r.json()["user"]["email"] == "alice@example.com"
    assert r.json()["user"]["role"] == "user"


# Password


def test_change_password_signs_out_other_sessions(backend, alice):
    phone = second_browser(backend, alice)
    r = change_password(alice, PASSWORD, NEW)
    assert r.status_code == 200, r.text
    # This browser carries on with a fresh session and token.
    alice.csrf = r.json()["csrf_token"]
    assert signed_in(alice)
    assert alice.patch("/auth/me", {"display_name": "Still here"}).status_code == 200
    # The other device is signed out.
    assert not signed_in(phone)
    # The new password works and the old one doesn't.
    assert login("alice@example.com", PASSWORD).status_code == 401
    assert login("alice@example.com", NEW).status_code == 200


def test_change_password_needs_the_current_one(alice):
    r = change_password(alice, "wrong password", NEW)
    assert r.status_code == 403
    assert r.json()["detail"] == "Your password is not correct"
    assert signed_in(alice)


@pytest.mark.parametrize(
    ("new", "status"),
    [("short", 422), ("x" * 129, 422), (PASSWORD, 422)],
)
def test_new_password_rules(alice, new, status):
    r = change_password(alice, PASSWORD, new)
    assert r.status_code == status


def test_password_guesses_are_rate_limited(backend, alice):
    for _ in range(backend.settings.login_per_email):
        change_password(alice, "guess guess guess", "x" * 12)
    r = change_password(alice, PASSWORD, NEW)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0


# Deleting the account


def test_delete_account_removes_listings_photos_files_and_sessions(backend, alice, bob):
    mine = [create(alice), create(alice, photo=False)]
    alice.upload(mine[0]["id"])  # a second photo on the first listing
    theirs = create(bob)
    my_ids = {mine[0]["id"], mine[1]["id"]}
    photo_ids = [p.id for p in backend.photos.photos.values() if str(p.listing_id) in my_ids]
    assert len(photo_ids) == 2
    for pid in photo_ids:
        backend.store.objects[full_key(pid)] = b"full"
        backend.store.objects[thumb_key(pid)] = b"thumb"
    phone = second_browser(backend, alice)

    r = alice.delete("/auth/me", {"password": PASSWORD})
    assert r.status_code == 204, r.text
    assert "waldo_session=" in r.headers["set-cookie"]

    assert not signed_in(alice)
    assert not signed_in(phone)
    assert all(full_key(pid) not in backend.store.objects for pid in photo_ids)
    assert all(thumb_key(pid) not in backend.store.objects for pid in photo_ids)
    assert {str(x.id) for x in backend.listings.listings.values()} == {theirs["id"]}
    assert login("alice@example.com", PASSWORD).status_code == 401
    # Bob is untouched.
    assert bob.get(f"/listings/{theirs['id']}").status_code == 200


def test_delete_account_needs_the_password(backend, alice):
    create(alice)
    r = alice.delete("/auth/me", {"password": "not my password"})
    assert r.status_code == 403
    assert signed_in(alice)
    assert len(backend.listings.listings) == 1


def test_delete_account_needs_session_and_csrf(alice):
    assert delete_as_anonymous().status_code == 401
    no_csrf = alice.client.request("DELETE", "/auth/me", json={"password": PASSWORD})
    assert no_csrf.status_code == 403
    assert signed_in(alice)


def test_delete_account_still_succeeds_when_storage_is_down(backend, alice, caplog):
    create(alice)
    backend.store.broken = True
    r = alice.delete("/auth/me", {"password": PASSWORD})
    assert r.status_code == 204
    assert not signed_in(alice)
    assert not backend.listings.listings
    assert any("photo files left in storage" in rec.message for rec in caplog.records)


def test_email_can_be_reused_after_deletion(alice):
    alice.delete("/auth/me", {"password": PASSWORD})
    body = {"email": "alice@example.com", "password": "another long password",
            "display_name": "New Alice"}
    r = TestClient(main.app).post("/auth/register", json=body)
    assert r.status_code == 201


# Sign-out keeps the session index tidy


def test_logout_ends_only_that_session(backend, alice):
    phone = second_browser(backend, alice)
    assert phone.post("/auth/logout").status_code == 204
    assert not signed_in(phone)
    assert signed_in(alice)
