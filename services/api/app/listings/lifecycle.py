"""Listing status rules (SRS 4.2), enforced by the api, never set directly.

    draft -> active -> claim_pending -> resolved -> closed
    active -> closed (withdrawn by the owner)
    claim_pending -> active (claim rejected or withdrawn)
    any visible status -> hidden -> active or removed (moderation)
"""

from dataclasses import dataclass

# Who may move a listing from one status to another.
OWNER, SYSTEM, MODERATOR = "owner", "system", "moderator"


@dataclass(frozen=True)
class Transition:
    action: str
    source: frozenset[str]
    target: str
    by: frozenset[str]


TRANSITIONS = {
    t.action: t
    for t in [
        Transition("publish", frozenset({"draft"}), "active", frozenset({OWNER})),
        Transition("withdraw", frozenset({"draft", "active"}), "closed", frozenset({OWNER})),
        # Driven by the claim flow (claims/rules.py): accepting a claim, the accepted claim
        # being rejected or withdrawn, and the return being confirmed.
        Transition("claim", frozenset({"active"}), "claim_pending", frozenset({SYSTEM})),
        Transition("release", frozenset({"claim_pending"}), "active", frozenset({SYSTEM})),
        Transition("resolve", frozenset({"claim_pending"}), "resolved", frozenset({SYSTEM})),
        Transition("close", frozenset({"resolved"}), "closed", frozenset({OWNER, SYSTEM})),
        # Moderation, also P2b.
        Transition(
            "hide",
            frozenset({"active", "claim_pending", "resolved"}),
            "hidden",
            frozenset({MODERATOR}),
        ),
        Transition("restore", frozenset({"hidden"}), "active", frozenset({MODERATOR})),
        Transition("remove", frozenset({"hidden"}), "removed", frozenset({MODERATOR})),
    ]
}

# Fields can change only while the listing is being set up or is open.
EDITABLE = frozenset({"draft", "active"})
# Seen by everyone; anything else is visible to its owner only, and to moderators when a
# moderator took it down (never drafts or listings the owner withdrew).
PUBLIC = frozenset({"active", "claim_pending", "resolved"})
MODERATOR_VISIBLE = PUBLIC | frozenset({"hidden", "removed"})


class TransitionError(Exception):
    pass


def check(action: str, current: str, actor: str) -> str:
    """Return the new status, or raise TransitionError if the move is not allowed."""
    transition = TRANSITIONS.get(action)
    if transition is None:
        raise TransitionError(f"Unknown action '{action}'")
    if actor not in transition.by:
        raise TransitionError(f"'{action}' is not allowed for {actor}")
    if current not in transition.source:
        raise TransitionError(f"Cannot {action} a listing that is {current.replace('_', ' ')}")
    return transition.target
