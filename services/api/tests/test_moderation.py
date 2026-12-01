"""Reports, the moderation queue, suspension and the audit trail (FR-022 to FR-024,
AC-08), against the in-memory backend."""

import uuid

import pytest

from tests.web import Browser, create

pytestmark = pytest.mark.usefixtures("backend")

PASSWORD = "correct horse battery"


@pytest.fixture
def mod(backend):
    m = Browser("mod", backend)
    backend.users.users[uuid.UUID(m.user_id)].role = "moderator"
    return m


@pytest.fixture
def carol(backend):
    return Browser("carol", backend)


@pytest.fixture
def listing(bob):
    """Bob's published found listing."""
    created = create(bob, kind="found", title="Phone by the canteen")
    assert bob.post(f"/listings/{created['id']}/publish").status_code == 200
    return created["id"]


def report(browser, listing_id, reason="suspicious", details=None):
    body = {"reason": reason} if details is None else {"reason": reason, "details": details}
    return browser.post(f"/listings/{listing_id}/reports", body)


def moderate(browser, listing_id, action, note=None):
    return browser.post(f"/moderation/listings/{listing_id}/{action}",
                        {} if note is None else {"note": note})


def audit_actions(mod, target_id=None):
    path = "/moderation/audit" + (f"?target_id={target_id}" if target_id else "")
    return [e["action"] for e in mod.get(path).json()["items"]]


def test_reports_reach_the_queue_oldest_first(alice, bob, carol, mod, listing):
    other = create(bob, kind="lost", title="Lost scarf")
    bob.post(f"/listings/{other['id']}/publish")
    rude = report(alice, listing, "inappropriate", "Rude words in the description")
    assert rude.status_code == 201
    assert report(carol, other["id"], "duplicate").status_code == 201
    assert report(carol, listing).status_code == 201

    items = mod.get("/moderation/reports").json()["items"]
    assert [i["listing"]["id"] for i in items] == [listing, other["id"]]
    first = items[0]
    assert first["owner"] == {"id": bob.user_id, "display_name": "Bob", "status": "active",
                              "role": "user"}
    assert [(r["reason"], r["details"]) for r in first["reports"]] == [
        ("inappropriate", "Rude words in the description"), ("suspicious", None),
    ]
    # Reporters stay anonymous, even to moderators' queue view.
    assert alice.user_id not in str(items) and carol.user_id not in str(items)


def test_what_can_be_reported(alice, bob, listing):
    assert report(alice, listing, "spam").status_code == 422
    assert report(bob, listing).status_code == 409  # their own
    draft = create(bob)
    assert report(alice, draft["id"]).status_code == 404
    assert report(alice, listing).status_code == 201
    assert report(alice, listing).status_code == 409  # one open report each
    alice.client.cookies.clear()
    anonymous = alice.client.post(f"/listings/{listing}/reports", json={"reason": "other"})
    assert anonymous.status_code == 401


def test_reports_are_rate_limited(alice, bob):
    for i in range(21):
        item = create(bob, kind="found", title=f"Thing {i}")
        bob.post(f"/listings/{item['id']}/publish")
        r = report(alice, item["id"])
    assert r.status_code == 429


def test_only_moderators_see_moderation(alice, listing):
    for path in ("/moderation/reports", "/moderation/audit"):
        assert alice.get(path).status_code == 404
    assert moderate(alice, listing, "hide").status_code == 404
    assert alice.post(f"/moderation/users/{alice.user_id}/suspend", {}).status_code == 404


def test_hide_restore_and_remove(alice, bob, mod, backend, listing):
    report(alice, listing)
    hidden = moderate(mod, listing, "hide", "Checking a scam report")
    assert hidden.json()["status"] == "hidden"
    assert alice.get(f"/listings/{listing}").status_code == 404  # gone for the public
    assert bob.get(f"/listings/{listing}").json()["status"] == "hidden"  # the owner still sees it
    seen = mod.get(f"/listings/{listing}")
    assert seen.status_code == 200 and seen.json()["status"] == "hidden"
    assert mod.get("/moderation/reports").json()["items"] == []  # the report is closed
    assert [n.kind for n in backend.notifications.items
            if str(n.user_id) == bob.user_id] == ["listing_moderated"]

    assert moderate(mod, listing, "restore").json()["status"] == "active"
    assert uuid.UUID(listing) in backend.matching.queued  # matched again
    assert moderate(mod, listing, "remove").status_code == 409  # hide first
    moderate(mod, listing, "hide")
    assert moderate(mod, listing, "remove").json()["status"] == "removed"
    assert moderate(mod, listing, "restore").status_code == 409  # removal is final
    assert audit_actions(mod, listing) == [
        "listing.remove", "listing.hide", "listing.restore", "listing.hide",
    ]
    hide = mod.get(f"/moderation/audit?target_id={listing}").json()["items"][-1]
    assert hide["actor"] == "Mod"
    assert hide["details"] == {"from": "active", "to": "hidden", "reports": 1,
                               "note": "Checking a scam report"}


def test_restore_returns_a_listing_to_where_it_was(alice, bob, mod, listing):
    claim = alice.post(f"/listings/{listing}/claims",
                       {"proof": "The lock screen shows a photo of a grey cat."}).json()
    bob.post(f"/claims/{claim['id']}/accept", {})
    moderate(mod, listing, "hide")
    assert moderate(mod, listing, "restore").json()["status"] == "claim_pending"
    assert bob.post(f"/claims/{claim['id']}/resolve", {}).status_code == 200


def test_removing_closes_the_listings_claims(alice, mod, listing):
    claim = alice.post(f"/listings/{listing}/claims",
                       {"proof": "The lock screen shows a photo of a grey cat."}).json()
    moderate(mod, listing, "hide")
    moderate(mod, listing, "remove")
    assert alice.get(f"/claims/{claim['id']}").json()["status"] == "closed"


def test_drafts_and_withdrawn_listings_stay_private(bob, mod):
    draft = create(bob)
    assert mod.get(f"/listings/{draft['id']}").status_code == 404
    assert moderate(mod, draft["id"], "hide").status_code == 404


def test_dismissing_keeps_the_listing(alice, mod, listing):
    report(alice, listing)
    assert mod.post(f"/moderation/listings/{listing}/dismiss",
                    {"note": "Looks fine"}).json() == {"dismissed": 1}
    assert alice.get(f"/listings/{listing}").json()["status"] == "active"
    assert mod.post(f"/moderation/listings/{listing}/dismiss", {}).status_code == 404
    assert audit_actions(mod)[0] == "report.dismiss"
    assert report(alice, listing).status_code == 201  # may report again later


def test_suspension_ends_sessions_and_blocks_sign_in(carol, mod, backend):
    assert carol.get("/auth/me").status_code == 200
    r = mod.post(f"/moderation/users/{carol.user_id}/suspend", {"note": "Scam listings"})
    assert r.status_code == 204
    assert carol.get("/auth/me").status_code == 401  # signed out everywhere
    login = carol.client.post("/auth/login",
                              json={"email": "carol@example.com", "password": PASSWORD})
    assert (login.status_code, login.json()["detail"]) == (403, "This account is suspended")
    # A wrong password still gets the plain answer, so suspension is not revealed by guessing.
    wrong = carol.client.post("/auth/login",
                              json={"email": "carol@example.com", "password": "wrong password!"})
    assert wrong.status_code == 401
    assert mod.post(f"/moderation/users/{carol.user_id}/suspend", {}).status_code == 409

    assert mod.post(f"/moderation/users/{carol.user_id}/reinstate", {}).status_code == 204
    login = carol.client.post("/auth/login",
                              json={"email": "carol@example.com", "password": PASSWORD})
    assert login.status_code == 200
    assert audit_actions(mod, carol.user_id) == ["user.reinstate", "user.suspend"]


def test_moderators_act_on_user_accounts_only(mod, backend):
    other = Browser("othermod", backend)
    backend.users.users[uuid.UUID(other.user_id)].role = "moderator"
    assert mod.post(f"/moderation/users/{other.user_id}/suspend", {}).status_code == 403
    assert mod.post(f"/moderation/users/{mod.user_id}/suspend", {}).status_code == 403
    assert mod.post(f"/moderation/users/{uuid.uuid4()}/suspend", {}).status_code == 404
    assert mod.post(f"/moderation/users/{other.user_id}/promote", {}).status_code == 404


def test_the_owner_hears_about_moderation(bob, mod, listing):
    moderate(mod, listing, "hide")
    item = bob.get("/me/notifications").json()["items"][0]
    assert (item["kind"], item["listing"]["id"]) == ("listing_moderated", listing)
