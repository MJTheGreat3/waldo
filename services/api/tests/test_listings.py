"""Listing endpoints against in-memory users, listings and fakeredis."""

from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient

from app import main
from app.accounts.deps import get_redis, get_repo
from app.listings.routes import get_listings
from app.settings import Settings, get_settings
from tests.fakes import InMemoryListings, InMemoryUsers

NOW = datetime.now(UTC)
LOST_BOTTLE = {
    "kind": "lost",
    "title": "Blue water bottle",
    "description": "Steel bottle with a dented lid, left near the library.",
    "category": "accessories",
    "area": "Library, ground floor",
    "occurred_from": (NOW - timedelta(days=2)).isoformat(),
    "occurred_to": (NOW - timedelta(days=1)).isoformat(),
}


@pytest.fixture
def listings():
    return InMemoryListings()


@pytest.fixture(autouse=True)
def app_overrides(listings):
    users, redis = InMemoryUsers(), FakeAsyncRedis()
    main.app.dependency_overrides[get_repo] = lambda: users
    main.app.dependency_overrides[get_redis] = lambda: redis
    main.app.dependency_overrides[get_listings] = lambda: listings
    main.app.dependency_overrides[get_settings] = lambda: Settings(cookie_secure=False)
    yield
    main.app.dependency_overrides.clear()


class Browser:
    """A signed-in client that sends its CSRF token like the frontend does."""

    def __init__(self, name: str):
        self.client = TestClient(main.app)
        r = self.client.post(
            "/auth/register",
            json={"email": f"{name}@example.com", "password": "correct horse battery",
                  "display_name": name.title()},
        )
        assert r.status_code == 201, r.text
        self.user_id = r.json()["user"]["id"]
        self.csrf = r.json()["csrf_token"]

    def get(self, path):
        return self.client.get(path)

    def post(self, path, json=None):
        return self.client.post(path, json=json, headers={"X-CSRF-Token": self.csrf})

    def patch(self, path, json):
        return self.client.patch(path, json=json, headers={"X-CSRF-Token": self.csrf})


@pytest.fixture
def alice():
    return Browser("alice")


@pytest.fixture
def bob():
    return Browser("bob")


def create(browser, **overrides):
    r = browser.post("/listings", json={**LOST_BOTTLE, **overrides})
    assert r.status_code == 201, r.text
    return r.json()


# Creating


def test_create_starts_as_a_draft(alice):
    listing = create(alice)
    assert listing["status"] == "draft"
    assert listing["owner_id"] == alice.user_id
    assert listing["is_owner"] is True
    assert listing["published_at"] is None


def test_create_needs_a_session():
    r = TestClient(main.app).post("/listings", json=LOST_BOTTLE)
    assert r.status_code == 401


def test_create_needs_the_csrf_token(alice):
    r = alice.client.post("/listings", json=LOST_BOTTLE)
    assert r.status_code == 403


def test_create_trims_text(alice):
    listing = create(alice, title="  Blue bottle  ", area="  Library ")
    assert listing["title"] == "Blue bottle"
    assert listing["area"] == "Library"


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "stolen"},
        {"title": "x"},
        {"title": "x" * 101},
        {"description": "too short"},
        {"description": "x" * 1001},
        {"category": "furniture"},
        {"area": "x"},
        {"occurred_from": (NOW + timedelta(days=1)).isoformat(),
         "occurred_to": (NOW + timedelta(days=2)).isoformat()},
        {"occurred_from": (NOW - timedelta(days=1)).isoformat(),
         "occurred_to": (NOW - timedelta(days=2)).isoformat()},
        {"occurred_from": "2026-11-01T10:00:00", "occurred_to": "2026-11-02T10:00:00"},
        {"status": "active"},
    ],
)
def test_create_validates_fields(alice, overrides):
    if overrides == {"status": "active"}:
        # Unknown fields are ignored: status is never set by the client.
        assert create(alice, **overrides)["status"] == "draft"
        return
    r = alice.post("/listings", json={**LOST_BOTTLE, **overrides})
    assert r.status_code == 422, overrides


# Reading


def test_drafts_are_private(alice, bob):
    listing = create(alice)
    path = f"/listings/{listing['id']}"
    assert alice.get(path).status_code == 200
    assert bob.get(path).status_code == 404
    assert TestClient(main.app).get(path).status_code == 404


def test_published_listings_are_public(alice, bob):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/publish")
    visitor = TestClient(main.app).get(f"/listings/{listing['id']}")
    assert visitor.status_code == 200
    assert visitor.json()["is_owner"] is False
    assert bob.get(f"/listings/{listing['id']}").json()["status"] == "active"


def test_unknown_listing(alice):
    assert alice.get("/listings/00000000-0000-0000-0000-000000000000").status_code == 404
    assert alice.get("/listings/not-a-uuid").status_code == 422


def test_my_listings_lists_only_mine_newest_first(alice, bob):
    first = create(alice, title="First")
    second = create(alice, title="Second")
    create(bob, title="Bob's")
    items = alice.get("/me/listings").json()["items"]
    assert [x["id"] for x in items] == [second["id"], first["id"]]


# Editing


def test_owner_edits_a_draft_and_an_active_listing(alice):
    listing = create(alice)
    r = alice.patch(f"/listings/{listing['id']}", {"title": "Steel water bottle"})
    assert r.status_code == 200
    assert r.json()["title"] == "Steel water bottle"
    assert r.json()["description"] == LOST_BOTTLE["description"]
    alice.post(f"/listings/{listing['id']}/publish")
    r = alice.patch(f"/listings/{listing['id']}", {"category": "other"})
    assert r.json()["category"] == "other"


def test_others_cannot_edit(alice, bob):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/publish")
    r = bob.patch(f"/listings/{listing['id']}", {"title": "Mine now"})
    assert r.status_code == 404


def test_closed_listings_cannot_be_edited(alice):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/withdraw")
    r = alice.patch(f"/listings/{listing['id']}", {"title": "Changed"})
    assert r.status_code == 409


def test_edit_rejects_a_range_that_breaks_with_the_stored_end(alice):
    listing = create(alice)
    start_after_end = (NOW - timedelta(hours=1)).isoformat()
    r = alice.patch(f"/listings/{listing['id']}", {"occurred_from": start_after_end})
    assert r.status_code == 422


def test_edit_cannot_change_kind_or_status(alice):
    listing = create(alice)
    r = alice.patch(f"/listings/{listing['id']}", {"kind": "found", "status": "resolved"})
    assert r.status_code == 200
    assert r.json()["kind"] == "lost"
    assert r.json()["status"] == "draft"


# Status actions


def test_publish_then_withdraw_records_history(alice, listings):
    listing = create(alice)
    r = alice.post(f"/listings/{listing['id']}/publish")
    assert r.json()["status"] == "active"
    assert r.json()["published_at"] is not None
    assert alice.post(f"/listings/{listing['id']}/withdraw").json()["status"] == "closed"
    trail = [(e.from_status, e.to_status) for e in listings.events]
    assert trail == [(None, "draft"), ("draft", "active"), ("active", "closed")]
    assert all(str(e.actor_id) == alice.user_id for e in listings.events)


def test_invalid_transitions_are_conflicts(alice):
    listing = create(alice)
    alice.post(f"/listings/{listing['id']}/publish")
    r = alice.post(f"/listings/{listing['id']}/publish")
    assert r.status_code == 409
    assert r.json()["detail"] == "Cannot publish a listing that is active"
    alice.post(f"/listings/{listing['id']}/withdraw")
    assert alice.post(f"/listings/{listing['id']}/publish").status_code == 409


def test_only_the_owner_changes_status(alice, bob):
    listing = create(alice)
    assert bob.post(f"/listings/{listing['id']}/publish").status_code == 404
    assert bob.post(f"/listings/{listing['id']}/withdraw").status_code == 404


def test_status_actions_need_the_csrf_token(alice):
    listing = create(alice)
    r = alice.client.post(f"/listings/{listing['id']}/publish")
    assert r.status_code == 403
