"""The notifications inbox (FR-017), against the in-memory backend."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.web import Browser, create

pytestmark = pytest.mark.usefixtures("backend")


def user_id(browser) -> uuid.UUID:
    return uuid.UUID(browser.get("/auth/me").json()["user"]["id"])


@pytest.fixture
def inbox(alice, bob, backend):
    """Two notifications for Alice about her listing, and one for Bob."""
    listing = create(alice, title="Blue umbrella")
    theirs = create(bob, kind="found", title="Umbrella by the library")
    lid = uuid.UUID(listing["id"])
    old = backend.notifications.add(user_id(alice), lid, minutes_ago=30)
    new = backend.notifications.add(user_id(alice), lid, minutes_ago=1)
    backend.notifications.add(user_id(bob), uuid.UUID(theirs["id"]))
    return listing["id"], old, new


def test_newest_first_with_the_unread_count(alice, inbox):
    listing_id, old, new = inbox
    body = alice.get("/me/notifications").json()
    assert body["unread"] == 2
    assert [n["id"] for n in body["items"]] == [str(new.id), str(old.id)]
    assert body["items"][0]["kind"] == "strong_match"
    expected = {"id": listing_id, "kind": "lost", "title": "Blue umbrella"}
    assert body["items"][0]["listing"] == expected
    assert body["items"][0]["read"] is False


def test_only_your_own(bob, inbox):
    body = bob.get("/me/notifications").json()
    assert body["unread"] == 1
    assert [n["listing"]["title"] for n in body["items"]] == ["Umbrella by the library"]


def test_mark_some_read(alice, bob, inbox):
    _, old, new = inbox
    assert alice.post("/me/notifications/read", {"ids": [str(old.id)]}).status_code == 204
    body = alice.get("/me/notifications").json()
    assert body["unread"] == 1
    assert {n["id"]: n["read"] for n in body["items"]} == {str(new.id): False, str(old.id): True}
    assert bob.get("/me/notifications").json()["unread"] == 1


def test_mark_all_read(alice, inbox):
    assert alice.post("/me/notifications/read", {}).status_code == 204
    assert alice.get("/me/notifications").json()["unread"] == 0


def test_someone_elses_ids_change_nothing(alice, bob, inbox):
    _, old, _ = inbox
    assert bob.post("/me/notifications/read", {"ids": [str(old.id)]}).status_code == 204
    assert alice.get("/me/notifications").json()["unread"] == 2


def test_needs_a_session_and_csrf(alice, inbox):
    assert TestClient(main.app).get("/me/notifications").status_code == 401
    r = alice.client.post("/me/notifications/read", json={})
    assert r.status_code == 403


def test_empty_inbox(backend):
    carol = Browser("carol", backend)
    assert carol.get("/me/notifications").json() == {"items": [], "unread": 0}
