"""Listing endpoints: create, read, edit and the owner's status actions."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.deps import current_user, optional_session
from app.accounts.sessions import Session
from app.db import get_db
from app.listings import lifecycle
from app.listings.repository import ListingRepository, SqlListingRepository
from app.listings.schemas import ListingIn, ListingOut, ListingPage, ListingPatch
from app.models import Listing, User

log = logging.getLogger("waldo.listings")
router = APIRouter(tags=["listings"])


def get_listings(db: Annotated[AsyncSession, Depends(get_db)]) -> ListingRepository:
    return SqlListingRepository(db)


Repo = Annotated[ListingRepository, Depends(get_listings)]
CurrentUser = Annotated[User, Depends(current_user)]

NOT_FOUND = "Listing not found"


def _out(listing: Listing, viewer_id: uuid.UUID | None) -> ListingOut:
    out = ListingOut.model_validate(listing, from_attributes=True)
    out.is_owner = viewer_id == listing.owner_id
    return out


async def _owned(repo: ListingRepository, listing_id: uuid.UUID, user: User) -> Listing:
    """The listing if the caller owns it. Others get 404, so they learn nothing."""
    listing = await repo.get(listing_id)
    if listing is None or listing.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return listing


@router.post("/listings", status_code=status.HTTP_201_CREATED)
async def create_listing(body: ListingIn, user: CurrentUser, repo: Repo) -> ListingOut:
    listing = await repo.create(user.id, body.model_dump())
    log.info("listing created", extra={"listing_id": str(listing.id), "kind": listing.kind})
    return _out(listing, user.id)


@router.get("/listings/{listing_id}")
async def get_listing(
    listing_id: uuid.UUID,
    repo: Repo,
    session: Annotated[Session | None, Depends(optional_session)],
) -> ListingOut:
    listing = await repo.get(listing_id)
    viewer = session.user_id if session else None
    if listing is None or (listing.status not in lifecycle.PUBLIC and listing.owner_id != viewer):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return _out(listing, viewer)


@router.patch("/listings/{listing_id}")
async def edit_listing(
    listing_id: uuid.UUID, body: ListingPatch, user: CurrentUser, repo: Repo
) -> ListingOut:
    listing = await _owned(repo, listing_id, user)
    if listing.status not in lifecycle.EDITABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A listing that is {listing.status.replace('_', ' ')} cannot be edited",
        )
    changes = body.model_dump(exclude_unset=True)
    # A partial update can still break the range against the stored value.
    start = changes.get("occurred_from", listing.occurred_from)
    end = changes.get("occurred_to", listing.occurred_to)
    if start > end:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The start of the date range must be before its end",
        )
    listing = await repo.update(listing, changes)
    return _out(listing, user.id)


async def _act(action: str, listing_id: uuid.UUID, user: User, repo: ListingRepository):
    listing = await _owned(repo, listing_id, user)
    try:
        target = lifecycle.check(action, listing.status, lifecycle.OWNER)
    except lifecycle.TransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    listing = await repo.set_status(listing, target, user.id)
    log.info(
        "listing status changed",
        extra={"listing_id": str(listing.id), "action": action, "status": target},
    )
    return _out(listing, user.id)


@router.post("/listings/{listing_id}/publish")
async def publish_listing(listing_id: uuid.UUID, user: CurrentUser, repo: Repo) -> ListingOut:
    return await _act("publish", listing_id, user, repo)


@router.post("/listings/{listing_id}/withdraw")
async def withdraw_listing(listing_id: uuid.UUID, user: CurrentUser, repo: Repo) -> ListingOut:
    return await _act("withdraw", listing_id, user, repo)


@router.get("/me/listings")
async def my_listings(user: CurrentUser, repo: Repo) -> ListingPage:
    return ListingPage(items=[_out(x, user.id) for x in await repo.list_by_owner(user.id)])
