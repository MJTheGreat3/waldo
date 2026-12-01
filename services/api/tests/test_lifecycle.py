import pytest

from app.listings import lifecycle


@pytest.mark.parametrize(
    ("action", "current", "actor", "expected"),
    [
        ("publish", "draft", "owner", "active"),
        ("withdraw", "draft", "owner", "closed"),
        ("withdraw", "active", "owner", "closed"),
        ("claim", "active", "system", "claim_pending"),
        ("release", "claim_pending", "system", "active"),
        ("resolve", "claim_pending", "system", "resolved"),
        ("close", "resolved", "owner", "closed"),
        ("hide", "active", "moderator", "hidden"),
        ("restore", "hidden", "moderator", "active"),
        ("remove", "hidden", "moderator", "removed"),
    ],
)
def test_allowed_transitions(action, current, actor, expected):
    assert lifecycle.check(action, current, actor) == expected


@pytest.mark.parametrize(
    ("action", "current", "actor"),
    [
        ("publish", "active", "owner"),  # already published
        ("publish", "closed", "owner"),  # no reopening a closed listing
        ("withdraw", "claim_pending", "owner"),  # a claim is in progress
        ("withdraw", "resolved", "owner"),
        ("claim", "active", "owner"),  # only the claim flow moves it
        ("resolve", "claim_pending", "owner"),  # resolved through the accepted claim
        ("hide", "active", "owner"),  # moderators only
        ("restore", "removed", "moderator"),  # removal is final
        ("publish", "removed", "owner"),
        ("teleport", "draft", "owner"),
    ],
)
def test_forbidden_transitions(action, current, actor):
    with pytest.raises(lifecycle.TransitionError):
        lifecycle.check(action, current, actor)


def test_every_status_is_reachable_and_known():
    from app.models import LISTING_STATUSES

    targets = {t.target for t in lifecycle.TRANSITIONS.values()} | {"draft"}
    assert targets == set(LISTING_STATUSES)
    for t in lifecycle.TRANSITIONS.values():
        assert t.source <= set(LISTING_STATUSES)
