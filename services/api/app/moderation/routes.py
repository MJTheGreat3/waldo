"""Reports and moderation endpoints (FR-022 to FR-024, ADR-013).

Anyone signed in may report a listing they can see. Everything under /moderation is
for moderators only; anyone else gets 404. Every moderation action is audited.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis.asyncio import Redis

from app.accounts import ratelimit
from app.accounts.deps import current_moderator, current_user, get_redis, get_sessions
from app.accounts.sessions import SessionStore
from app.listings import lifecycle
from app.listings.routes import Matching, Repo, Users, _out
from app.models import User
from app.moderation.repository import Conflict, ListingAction, Moderation
from app.moderation.schemas import (
    AuditOut,
    AuditPage,
    NoteIn,
    OwnerOut,
    QueueItem,
    QueuePage,
    ReportIn,
    ReportOut,
)
from app.photos.deps import Photos

log = logging.getLogger("waldo.moderation")
router = APIRouter(tags=["moderation"])

CurrentUser = Annotated[User, Depends(current_user)]
Moderator = Annotated[User, Depends(current_moderator)]
RedisClient = Annotated[Redis, Depends(get_redis)]
Sessions = Annotated[SessionStore, Depends(get_sessions)]

REPORTS_PER_HOUR = 20
LISTING_ACTIONS = ("hide", "restore", "remove")


@router.post("/listings/{listing_id}/reports", status_code=status.HTTP_201_CREATED)
async def report_listing(
    listing_id: uuid.UUID,
    body: ReportIn,
    user: CurrentUser,
    listings: Repo,
    moderation: Moderation,
    redis: RedisClient,
) -> ReportOut:
    """FR-022. The reporter is never shown to the listing's owner."""
    listing = await listings.get(listing_id)
    if listing is None or listing.status not in lifecycle.PUBLIC:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    if listing.owner_id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot report your own listing")
    allowed, retry_after = await ratelimit.allow(
        redis, f"reports:{user.id}", REPORTS_PER_HOUR, 3600
    )
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many reports, try again later",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        report = await moderation.report(listing.id, user.id, body.reason, body.details)
    except Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    log.info("listing reported", extra={"listing_id": str(listing.id), "reason": body.reason})
    return ReportOut.model_validate(report, from_attributes=True)


@router.get("/moderation/reports")
async def report_queue(_: Moderator, moderation: Moderation, photos: Photos) -> QueuePage:
    """FR-023: listings with open reports, the longest waiting first."""
    rows = await moderation.queue()
    found = await photos.for_listings([listing.id for listing, _, _ in rows])
    return QueuePage(
        items=[
            QueueItem(
                listing=_out(listing, None, found.get(listing.id, [])),
                owner=OwnerOut.model_validate(owner, from_attributes=True),
                reports=[ReportOut.model_validate(r, from_attributes=True) for r in reports],
            )
            for listing, owner, reports in rows
        ]
    )


@router.post("/moderation/listings/{listing_id}/dismiss")
async def dismiss_reports(
    listing_id: uuid.UUID, body: NoteIn, moderator: Moderator, moderation: Moderation
) -> dict:
    """Nothing wrong with the listing: its open reports close, and it stays as it is."""
    closed = await moderation.dismiss(listing_id, moderator.id, body.note)
    if not closed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No open reports on this listing")
    log.info("reports dismissed", extra={"listing_id": str(listing_id), "reports": closed})
    return {"dismissed": closed}


@router.post("/moderation/listings/{listing_id}/{action}")
async def moderate_listing(
    listing_id: uuid.UUID,
    action: str,
    body: NoteIn,
    moderator: Moderator,
    listings: Repo,
    moderation: Moderation,
    photos: Photos,
    matching: Matching,
):
    """Hide, restore or remove a listing (FR-023). Its open reports close as actioned and
    its owner is notified."""
    if action not in LISTING_ACTIONS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown action '{action}'")
    listing = await listings.get(listing_id)
    # Not drafts or listings their owner withdrew: those are nobody else's business.
    if listing is None or listing.status not in lifecycle.MODERATOR_VISIBLE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    try:
        after = lifecycle.check(action, listing.status, lifecycle.MODERATOR)
    except lifecycle.TransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    if action == "restore":
        # Back to where it was before it was hidden: a listing hidden mid-claim or after
        # its return comes back as that, not as a fresh active listing.
        before_hidden = await moderation.status_before_hidden(listing.id)
        if before_hidden in lifecycle.PUBLIC:
            after = before_hidden
    before = listing.status
    try:
        closed = await moderation.act(
            ListingAction(listing, moderator.id, action, before, after, body.note)
        )
    except Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    log.info(
        "listing moderated",
        extra={"listing_id": str(listing.id), "action": action, "status": after, "reports": closed},
    )
    if after == "active":
        await matching.listing_changed(listing.id)
    listing = await listings.get(listing_id)
    found = await photos.for_listings([listing.id])
    return _out(listing, moderator.id, found.get(listing.id, []))


@router.post("/moderation/users/{user_id}/{action}", status_code=status.HTTP_204_NO_CONTENT)
async def moderate_user(
    user_id: uuid.UUID,
    action: str,
    body: NoteIn,
    moderator: Moderator,
    users: Users,
    moderation: Moderation,
    sessions: Sessions,
) -> Response:
    """Suspend or reinstate an account (FR-023). Moderators act on ordinary users only."""
    target_status = {"suspend": "suspended", "reinstate": "active"}.get(action)
    if target_status is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown action '{action}'")
    user = await users.get_by_id(user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user.id == moderator.id or user.role != "user":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Moderators can only act on user accounts")
    if user.status == target_status:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The account is already {target_status}")
    await moderation.set_user_status(user, target_status, moderator.id, body.note)
    ended = await sessions.delete_all(user.id) if target_status == "suspended" else 0
    log.info(
        "account moderated",
        extra={"user_id": str(user.id), "action": action, "sessions_ended": ended},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/moderation/audit")
async def audit_trail(
    _: Moderator,
    moderation: Moderation,
    target_id: Annotated[uuid.UUID | None, Query()] = None,
) -> AuditPage:
    """FR-024: who did what to what, newest first; for one listing, claim or user if asked."""
    rows = await moderation.audit_log(target_id)
    return AuditPage(
        items=[
            AuditOut(
                id=e.id,
                actor=name or "deleted user",
                action=e.action,
                target_type=e.target_type,
                target_id=e.target_id,
                details=e.details or {},
                created_at=e.created_at,
            )
            for e, name in rows
        ]
    )
