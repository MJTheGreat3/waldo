"""Claim endpoints (FR-018 to FR-021, NFR-008, NFR-010, ADR-012).

Only the claimant, the listing's owner and moderators can see a claim; anyone
else gets 404, so they cannot even tell it exists. Every change goes through
claims/rules.py and, where the listing moves too, listings/lifecycle.py.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from redis.asyncio import Redis

from app.accounts import ratelimit
from app.accounts.deps import current_user, get_redis
from app.claims import rules
from app.claims.repository import Change, Claims, Conflict
from app.claims.schemas import (
    ActionIn,
    ClaimIn,
    ClaimOut,
    ClaimPage,
    ClaimSummary,
    MessageOut,
)
from app.listings import lifecycle
from app.listings.routes import Repo as Listings
from app.listings.routes import can_view
from app.matches.repository import MatchRepository
from app.matches.routes import get_matches
from app.matches.schemas import MyListing
from app.models import Claim, Listing, User

log = logging.getLogger("waldo.claims")
router = APIRouter(tags=["claims"])

CurrentUser = Annotated[User, Depends(current_user)]
Matches = Annotated[MatchRepository, Depends(get_matches)]
RedisClient = Annotated[Redis, Depends(get_redis)]

NOT_FOUND = "Claim not found"
# Claims notify someone and hold their attention; ten an hour is plenty for a real user.
CLAIMS_PER_HOUR = 10
MODERATOR_ROLES = frozenset({"moderator"})


def role_of(user: User, claim: Claim, listing: Listing) -> str | None:
    if user.id == claim.claimant_id:
        return rules.CLAIMANT
    if user.id == listing.owner_id:
        return rules.OWNER
    if user.role in MODERATOR_ROLES:
        return rules.MODERATOR
    return None


def next_actions(role: str, claim: Claim, listing: Listing) -> list[str]:
    allowed = [
        a.name for a in rules.ACTIONS.values() if role in a.by and claim.status in a.source
    ]
    # Accepting puts the listing on hold, which needs it active.
    if listing.status != "active":
        allowed = [a for a in allowed if a != "accept"]
    return allowed


def _summary(claim: Claim, listing: Listing, role: str) -> ClaimSummary:
    return ClaimSummary(
        id=claim.id,
        status=claim.status,
        role=role,
        listing=MyListing(id=listing.id, kind=listing.kind, title=listing.title),
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


async def _detail(claims, claim: Claim, listing: Listing, role: str) -> ClaimOut:
    messages = await claims.messages(claim.id)
    names = await claims.names([claim.claimant_id, listing.owner_id])

    def author(author_id):
        if author_id is None:
            return "deleted"
        if author_id == claim.claimant_id:
            return "claimant"
        if author_id == listing.owner_id:
            return "owner"
        return "moderator"

    return ClaimOut(
        **_summary(claim, listing, role).model_dump(),
        proof=claim.proof,
        claimant_name=names.get(claim.claimant_id, "Deleted user"),
        owner_name=names.get(listing.owner_id, "Deleted user"),
        match_id=claim.match_id,
        messages=[
            MessageOut(id=m.id, author=author(m.author_id), body=m.body, created_at=m.created_at)
            for m in messages
        ],
        actions=next_actions(role, claim, listing),
    )


async def _visible(claims, claim_id: uuid.UUID, user: User) -> tuple[Claim, Listing, str]:
    found = await claims.get(claim_id)
    role = role_of(user, *found) if found else None
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return *found, role


@router.post("/listings/{listing_id}/claims", status_code=status.HTTP_201_CREATED)
async def create_claim(
    listing_id: uuid.UUID,
    body: ClaimIn,
    user: CurrentUser,
    listings: Listings,
    claims: Claims,
    matches: Matches,
    redis: RedisClient,
) -> ClaimOut:
    listing = await listings.get(listing_id)
    if listing is None or not can_view(listing, user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    if listing.owner_id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot claim your own listing")
    if listing.status != "active":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A listing that is {listing.status.replace('_', ' ')} takes no new claims",
        )
    if body.match_id is not None:
        # Only a match between this listing and one of the caller's own.
        match = await matches.get_for_owner(body.match_id, user.id)
        if match is None or match.other.id != listing.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown match")
    allowed, retry_after = await ratelimit.allow(
        redis, f"claims:{user.id}", CLAIMS_PER_HOUR, 3600
    )
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many claims, try again later",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        claim = await claims.create(listing, user.id, body.proof, body.match_id)
    except Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    log.info("claim created", extra={"claim_id": str(claim.id), "listing_id": str(listing.id)})
    return await _detail(claims, claim, listing, rules.CLAIMANT)


@router.get("/me/claims")
async def my_claims(user: CurrentUser, claims: Claims) -> ClaimPage:
    rows = await claims.for_user(user.id)
    return ClaimPage(
        items=[
            _summary(c, x, rules.CLAIMANT if c.claimant_id == user.id else rules.OWNER)
            for c, x in rows
        ]
    )


@router.get("/claims/{claim_id}")
async def get_claim(claim_id: uuid.UUID, user: CurrentUser, claims: Claims) -> ClaimOut:
    claim, listing, role = await _visible(claims, claim_id, user)
    if role == rules.MODERATOR:
        # A moderator reading someone's private proof is itself worth a record.
        await claims.audit(user.id, "claim.view", "claim", claim.id, {"role": role})
    return await _detail(claims, claim, listing, role)


@router.post("/claims/{claim_id}/{action}")
async def act_on_claim(
    claim_id: uuid.UUID, action: str, body: ActionIn, user: CurrentUser, claims: Claims
) -> ClaimOut:
    claim, listing, role = await _visible(claims, claim_id, user)
    try:
        target = rules.check(action, claim.status, role, body.message is not None)
    except rules.UnknownAction as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
    except rules.MessageRequired as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except rules.ClaimError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None

    listing_status = None
    move = rules.listing_action(action, claim.status)
    if move:
        try:
            after = lifecycle.check(move, listing.status, lifecycle.SYSTEM)
        except lifecycle.TransitionError:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Cannot {action} while the listing is {listing.status.replace('_', ' ')}",
            ) from None
        listing_status = (listing.status, after)

    # The other side hears about it; a moderator's decision reaches both.
    others = {rules.CLAIMANT: [listing.owner_id], rules.OWNER: [claim.claimant_id]}
    notify = others.get(role, [claim.claimant_id, listing.owner_id])
    decision = target != claim.status and action not in ("ask", "answer")
    change = Change(
        claim=claim,
        actor_id=user.id,
        action=action,
        status=target,
        listing_status=listing_status,
        message=body.message,
        notify=notify,
        audit={"role": role, "from": claim.status, "to": target} if decision else None,
        close_others=action == "resolve",
    )
    try:
        await claims.apply(change)
    except Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    claim, listing = await claims.get(claim_id)
    log.info(
        "claim changed",
        extra={"claim_id": str(claim.id), "action": action, "status": claim.status, "role": role},
    )
    return await _detail(claims, claim, listing, role)
