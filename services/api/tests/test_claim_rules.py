"""Claim statuses and who may change them (claims/rules.py)."""

import pytest

from app.claims import rules


@pytest.mark.parametrize(
    ("action", "current", "role", "expected"),
    [
        ("ask", "pending", "owner", "info_requested"),
        ("answer", "info_requested", "claimant", "pending"),
        ("accept", "pending", "owner", "accepted"),
        ("accept", "info_requested", "owner", "accepted"),
        ("reject", "accepted", "owner", "rejected"),
        ("reject", "pending", "moderator", "rejected"),
        ("withdraw", "accepted", "claimant", "withdrawn"),
        ("resolve", "accepted", "owner", "resolved"),
        ("resolve", "accepted", "claimant", "resolved"),
        ("message", "accepted", "claimant", "accepted"),
    ],
)
def test_allowed(action, current, role, expected):
    assert rules.check(action, current, role, has_message=True) == expected


@pytest.mark.parametrize(
    ("action", "current", "role"),
    [
        ("accept", "pending", "claimant"),  # nobody accepts their own claim
        ("accept", "pending", "moderator"),  # moderators can stop a claim, not grant one
        ("answer", "info_requested", "owner"),
        ("resolve", "pending", "owner"),  # only an accepted claim is resolved
        ("withdraw", "resolved", "claimant"),  # finished claims stay finished
        ("reject", "closed", "moderator"),
        ("message", "rejected", "owner"),
        ("message", "pending", "moderator"),
    ],
)
def test_forbidden(action, current, role):
    with pytest.raises(rules.ClaimError):
        rules.check(action, current, role, has_message=True)


def test_questions_and_answers_need_text():
    with pytest.raises(rules.MessageRequired):
        rules.check("ask", "pending", "owner", has_message=False)
    assert rules.check("accept", "pending", "owner", has_message=False) == "accepted"


def test_unknown_action():
    with pytest.raises(rules.UnknownAction):
        rules.check("teleport", "pending", "owner", has_message=False)


@pytest.mark.parametrize(
    ("action", "current", "expected"),
    [
        ("accept", "pending", "claim"),
        ("reject", "accepted", "release"),
        ("withdraw", "accepted", "release"),
        ("reject", "pending", None),  # the listing was never held
        ("resolve", "accepted", "resolve"),
        ("ask", "pending", None),
    ],
)
def test_listing_follows(action, current, expected):
    assert rules.listing_action(action, current) == expected
