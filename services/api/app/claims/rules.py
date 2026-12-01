"""Claim statuses and who may change them (SRS 4.3, ADR-012). Enforced by the api.

    pending <-> info_requested        the owner asks, the claimant answers
    pending | info_requested -> accepted     listing: active -> claim_pending
    accepted -> resolved              listing: claim_pending -> resolved; other open claims close
    open -> rejected (owner or moderator) | withdrawn (claimant)
                                      an accepted one releases the listing back to active
    open -> closed                    the listing was withdrawn, resolved or removed
"""

from dataclasses import dataclass

CLAIMANT, OWNER, MODERATOR = "claimant", "owner", "moderator"

OPEN = frozenset({"pending", "info_requested", "accepted"})
_OWNER, _CLAIMANT = frozenset({OWNER}), frozenset({CLAIMANT})
_PARTIES = frozenset({OWNER, CLAIMANT})


@dataclass(frozen=True)
class Action:
    name: str
    source: frozenset[str]
    # None keeps the status (a plain message).
    target: str | None
    by: frozenset[str]
    message: str  # "required" or "optional"


ACTIONS = {
    a.name: a
    for a in [
        Action("ask", frozenset({"pending"}), "info_requested", _OWNER, "required"),
        Action("answer", frozenset({"info_requested"}), "pending", _CLAIMANT, "required"),
        Action("accept", frozenset({"pending", "info_requested"}), "accepted", _OWNER, "optional"),
        Action("reject", OPEN, "rejected", frozenset({OWNER, MODERATOR}), "optional"),
        Action("withdraw", OPEN, "withdrawn", _CLAIMANT, "optional"),
        Action("resolve", frozenset({"accepted"}), "resolved", _PARTIES, "optional"),
        Action("message", OPEN, None, _PARTIES, "required"),
    ]
}


class ClaimError(Exception):
    pass


class UnknownAction(ClaimError):
    pass


class MessageRequired(ClaimError):
    pass


def check(action: str, current: str, role: str, has_message: bool) -> str:
    """Return the claim's new status, or raise ClaimError if the move is not allowed."""
    rule = ACTIONS.get(action)
    if rule is None:
        raise UnknownAction(f"Unknown action '{action}'")
    if role not in rule.by:
        raise ClaimError(f"'{action}' is not allowed for the {role}")
    if current not in rule.source:
        raise ClaimError(f"Cannot {action} a claim that is {current.replace('_', ' ')}")
    if rule.message == "required" and not has_message:
        raise MessageRequired(f"'{action}' needs a message")
    return rule.target or current


def listing_action(action: str, current: str) -> str | None:
    """The listing transition (listings/lifecycle.py) that goes with a claim change."""
    if action == "accept":
        return "claim"
    if action in ("reject", "withdraw") and current == "accepted":
        return "release"
    if action == "resolve":
        return "resolve"
    return None
