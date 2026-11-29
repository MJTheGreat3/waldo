"""Listing endpoints against in-memory users, listings and fakeredis."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.web import LOST_BOTTLE, NOW, create

pytestmark = pytest.mark.usefixtures("backend")


# Creating


def test_create_starts_as_a_draft(alice):
    listing = create(alice)
    assert listing["status"] == "draft"
    # Owners are never named in listings, so nobody can link one owner's listings.
    assert "owner_id" not in listing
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


def test_publish_then_withdraw_records_history(alice, backend):
    listings = backend.listings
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


def test_publishing_needs_a_photo(alice):
    listing = create(alice, photo=False)
    r = alice.post(f"/listings/{listing['id']}/publish")
    assert r.status_code == 409
    assert r.json()["detail"] == "Add at least one photo before publishing"
    assert alice.get(f"/listings/{listing['id']}").json()["status"] == "draft"


def test_listings_include_their_photos(alice):
    listing = create(alice)
    photos = alice.get(f"/listings/{listing['id']}").json()["photos"]
    assert len(photos) == 1
    assert photos[0]["url"] == f"/photos/{photos[0]['id']}"
    assert photos[0]["thumb_url"] == f"/photos/{photos[0]['id']}/thumb"
    mine = alice.get("/me/listings").json()["items"]
    assert [len(x["photos"]) for x in mine] == [1]
