"""Claims (FR-018 to FR-021) and who can see them (NFR-008, NFR-010, AC-07, AC-09)."""

import uuid

import pytest

from tests.web import Browser, create

pytestmark = pytest.mark.usefixtures("backend")

PROOF = "Sticker of a red fox under the base, and a scratch across the lid."


@pytest.fixture
def carol(backend):
    return Browser("carol", backend)


@pytest.fixture
def found(bob):
    """Bob's published found listing."""
    listing = create(bob, kind="found", title="Blue bottle at the library")
    assert bob.post(f"/listings/{listing['id']}/publish").status_code == 200
    return listing["id"]


def claim(browser, listing_id, proof=PROOF, **extra):
    return browser.post(f"/listings/{listing_id}/claims", {"proof": proof, **extra})


def act(browser, claim_id, action, message=None):
    body = {} if message is None else {"message": message}
    return browser.post(f"/claims/{claim_id}/{action}", body)


def status_of(browser, listing_id):
    return browser.get(f"/listings/{listing_id}").json()["status"]


def kinds(backend, browser):
    return [n.kind for n in backend.notifications.items if str(n.user_id) == browser.user_id]


def test_the_whole_story(alice, bob, backend, found):
    r = claim(alice, found)
    assert r.status_code == 201, r.text
    c = r.json()
    assert (c["status"], c["role"], c["proof"]) == ("pending", "claimant", PROOF)
    assert c["actions"] == ["withdraw", "message"]
    assert kinds(backend, bob) == ["claim_received"]

    seen = bob.get(f"/claims/{c['id']}").json()
    assert (seen["role"], seen["proof"], seen["claimant_name"]) == ("owner", PROOF, "Alice")
    assert "accept" in seen["actions"]
    assert bob.get("/me/claims").json()["items"][0]["role"] == "owner"

    assert act(bob, c["id"], "ask", "What colour is the strap?").json()["status"] == (
        "info_requested"
    )
    answered = act(alice, c["id"], "answer", "Black, with a frayed end.").json()
    assert answered["status"] == "pending"
    assert [(m["author"], m["body"]) for m in answered["messages"]] == [
        ("owner", "What colour is the strap?"),
        ("claimant", "Black, with a frayed end."),
    ]

    assert act(bob, c["id"], "accept").json()["status"] == "accepted"
    assert status_of(bob, found) == "claim_pending"
    act(alice, c["id"], "message", "I can pick it up at 5 at the library desk.")

    done = act(alice, c["id"], "resolve").json()
    assert (done["status"], done["actions"]) == ("resolved", [])
    assert status_of(bob, found) == "resolved"
    # Each side hears about the other's moves: Bob asked and accepted; Alice answered,
    # wrote and resolved.
    assert kinds(backend, alice) == ["claim_update", "claim_update"]
    assert kinds(backend, bob) == ["claim_received"] + ["claim_update"] * 3
    assert [a.action for a in backend.claims.audits] == [
        "claim.create", "claim.accept", "claim.resolve",
    ]
    # Audit records hold statuses, never the proof or messages.
    assert all(PROOF not in str(a.details) for a in backend.claims.audits)


def test_strangers_and_visitors_see_nothing(alice, bob, carol, found):
    c = claim(alice, found).json()
    assert carol.get(f"/claims/{c['id']}").status_code == 404
    assert act(carol, c["id"], "reject").status_code == 404
    assert carol.get("/me/claims").json()["items"] == []
    assert PROOF not in carol.get(f"/listings/{found}").text
    bob.client.cookies.clear()
    assert bob.client.get(f"/claims/{c['id']}").status_code == 401
    assert act(carol, uuid.uuid4(), "reject").status_code == 404


def test_only_open_listings_of_others(alice, bob, found):
    assert claim(bob, found).status_code == 409  # their own
    draft = create(bob, kind="found")
    assert claim(alice, draft["id"]).status_code == 404  # not public
    assert claim(alice, found, proof="too short").status_code == 422
    assert claim(alice, found).status_code == 201
    assert claim(alice, found).status_code == 409  # one open claim each
    withdrawn = alice.get("/me/claims").json()["items"][0]["id"]
    act(alice, withdrawn, "withdraw")
    assert claim(alice, found).status_code == 201  # may try again after withdrawing


def test_each_side_does_only_its_part(alice, bob, found):
    c = claim(alice, found).json()["id"]
    assert act(alice, c, "accept").status_code == 409
    assert act(bob, c, "answer", "hi").status_code == 409
    assert act(bob, c, "ask").status_code == 422  # a question needs text
    assert act(bob, c, "resolve").status_code == 409  # not accepted yet
    assert act(bob, c, "teleport").status_code == 404


def test_one_accepted_claim_holds_the_listing(alice, bob, carol, backend, found):
    first = claim(alice, found).json()["id"]
    second = claim(carol, found).json()["id"]
    assert act(bob, first, "accept").status_code == 200
    assert act(bob, second, "accept").status_code == 409
    assert "accept" not in bob.get(f"/claims/{second}").json()["actions"]
    assert claim(Browser("dave", backend), found).status_code == 409  # on hold

    assert act(bob, first, "reject", "The sticker is wrong.").json()["status"] == "rejected"
    assert status_of(bob, found) == "active"
    assert act(bob, second, "accept").status_code == 200


def test_resolving_closes_the_other_claims(alice, bob, carol, backend, found):
    first = claim(alice, found).json()["id"]
    second = claim(carol, found).json()["id"]
    act(bob, first, "accept")
    act(bob, first, "resolve")
    assert carol.get(f"/claims/{second}").json()["status"] == "closed"
    assert "claim_update" in kinds(backend, carol)


def test_withdrawing_the_accepted_claim_reopens_the_listing(alice, bob, found):
    c = claim(alice, found).json()["id"]
    act(bob, c, "accept")
    assert act(alice, c, "withdraw").json()["status"] == "withdrawn"
    assert status_of(bob, found) == "active"


def test_withdrawing_the_listing_closes_its_claims(alice, bob, found):
    c = claim(alice, found).json()["id"]
    assert bob.post(f"/listings/{found}/withdraw").status_code == 200
    assert alice.get(f"/claims/{c}").json()["status"] == "closed"


def test_moderators_can_read_and_stop_a_claim(alice, bob, carol, backend, found):
    backend.users.users[uuid.UUID(carol.user_id)].role = "moderator"
    c = claim(alice, found).json()["id"]
    seen = carol.get(f"/claims/{c}").json()
    assert (seen["role"], seen["proof"], seen["actions"]) == ("moderator", PROOF, ["reject"])
    assert backend.claims.audits[-1].action == "claim.view"
    assert act(carol, c, "accept").status_code == 409
    assert act(carol, c, "reject", "Reported as a scam.").json()["status"] == "rejected"
    assert backend.claims.audits[-1].details["role"] == "moderator"
    assert "claim_update" in kinds(backend, alice) and "claim_update" in kinds(backend, bob)


def test_deleting_the_claimant_reopens_the_listing(alice, bob, found):
    c = claim(alice, found).json()["id"]
    act(bob, c, "accept")
    assert alice.delete("/auth/me", {"password": "correct horse battery"}).status_code == 204
    assert status_of(bob, found) == "active"
    assert bob.get(f"/claims/{c}").status_code == 404


def test_a_match_must_be_the_callers_and_this_listings(alice, bob, backend, found):
    mine = create(alice)
    alice.post(f"/listings/{mine['id']}/publish")
    match = backend.matches.add(uuid.UUID(mine["id"]), uuid.UUID(found))
    assert claim(alice, found, match_id=str(uuid.uuid4())).status_code == 422
    r = claim(alice, found, match_id=str(match.id))
    assert r.status_code == 201
    assert r.json()["match_id"] == str(match.id)


def test_claims_are_rate_limited(alice, bob, backend):
    for i in range(11):
        listing = create(bob, kind="found", title=f"Found thing {i}")
        bob.post(f"/listings/{listing['id']}/publish")
        r = claim(alice, listing["id"])
    assert r.status_code == 429


def test_claim_notifications_in_the_inbox(alice, bob, found):
    c = claim(alice, found).json()["id"]
    item = bob.get("/me/notifications").json()["items"][0]
    assert (item["kind"], item["claim_id"], item["listing"]["id"]) == ("claim_received", c, found)
