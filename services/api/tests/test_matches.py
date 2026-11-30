"""Match suggestions and feedback (FR-015, FR-016), against the in-memory backend."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.web import Browser, create

pytestmark = pytest.mark.usefixtures("backend")


@pytest.fixture
def carol(backend):
    return Browser("carol", backend)


def published(browser, **fields) -> str:
    listing = create(browser, **fields)
    assert browser.post(f"/listings/{listing['id']}/publish").status_code == 200
    return listing["id"]


@pytest.fixture
def pair(alice, bob, backend):
    """Alice lost an umbrella; Bob found one; the worker matched them."""
    lost = published(alice, title="Blue umbrella")
    found = published(bob, kind="found", title="Umbrella by the library")
    match = backend.matches.add(uuid.UUID(lost), uuid.UUID(found))
    return lost, found, str(match.id)


def test_each_owner_sees_the_match_from_their_side(alice, bob, pair):
    lost, found, match_id = pair
    [mine] = alice.get("/me/matches").json()["items"]
    assert mine["id"] == match_id
    assert mine["listing"] == {"id": lost, "kind": "lost", "title": "Blue umbrella"}
    assert mine["other"]["id"] == found
    assert mine["other"]["is_owner"] is False
    assert mine["other"]["photos"], "the other listing's photos come along"
    assert mine["band"] == "high"
    assert set(mine["signals"]) == {"visual", "category", "area", "time"}
    assert mine["feedback"] is None

    [theirs] = bob.get("/me/matches").json()["items"]
    assert (theirs["listing"]["id"], theirs["other"]["id"]) == (found, lost)


def test_nothing_about_the_other_owner_is_shown(alice, pair):
    other = alice.get("/me/matches").json()["items"][0]["other"]
    assert "owner_id" not in other
    assert not any("@" in str(value) for value in other.values())


def test_nobody_else_sees_it(carol, pair):
    lost, _, match_id = pair
    assert carol.get("/me/matches").json() == {"items": []}
    assert carol.get(f"/listings/{lost}/matches").status_code == 404
    assert carol.put(f"/matches/{match_id}/feedback", {"verdict": "helpful"}).status_code == 404


def test_matches_need_a_session(pair):
    client = TestClient(main.app)
    assert client.get("/me/matches").status_code == 401


def test_one_listings_matches(alice, backend, pair):
    lost, _, match_id = pair
    other_listing = published(alice, title="Red scarf")
    assert [m["id"] for m in alice.get(f"/listings/{lost}/matches").json()["items"]] == [match_id]
    assert alice.get(f"/listings/{other_listing}/matches").json() == {"items": []}


def test_best_first(alice, bob, backend, pair):
    lost, _, best = pair
    weaker = published(bob, kind="found", title="Grey umbrella")
    backend.matches.add(uuid.UUID(lost), uuid.UUID(weaker), band="low", score=0.5)
    ids = [m["id"] for m in alice.get("/me/matches").json()["items"]]
    assert ids[0] == best and len(ids) == 2


def test_a_withdrawn_listing_takes_its_matches_with_it(alice, bob, pair):
    _, found, _ = pair
    assert bob.post(f"/listings/{found}/withdraw").status_code == 200
    assert alice.get("/me/matches").json() == {"items": []}
    assert bob.get("/me/matches").json() == {"items": []}


def test_feedback_is_per_owner_and_can_change(alice, bob, pair):
    _, _, match_id = pair
    path = f"/matches/{match_id}/feedback"
    assert alice.put(path, {"verdict": "helpful"}).status_code == 204
    assert alice.get("/me/matches").json()["items"][0]["feedback"] == "helpful"
    assert bob.get("/me/matches").json()["items"][0]["feedback"] is None

    assert alice.put(path, {"verdict": "confirmed"}).status_code == 204
    assert alice.get("/me/matches").json()["items"][0]["feedback"] == "confirmed"
    assert alice.delete(path).status_code == 204
    assert alice.get("/me/matches").json()["items"][0]["feedback"] is None


def test_feedback_must_be_one_of_the_three(alice, pair):
    _, _, match_id = pair
    r = alice.put(f"/matches/{match_id}/feedback", {"verdict": "maybe"})
    assert r.status_code == 422


def test_feedback_on_an_unknown_match_is_not_found(alice):
    assert alice.put(f"/matches/{uuid.uuid4()}/feedback", {"verdict": "helpful"}).status_code == 404
    assert alice.delete(f"/matches/{uuid.uuid4()}/feedback").status_code == 404
