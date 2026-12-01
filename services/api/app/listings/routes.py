"""Listing endpoints: create, read, edit and the owner's status actions."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.deps import MODERATOR_ROLES, current_user, get_repo, optional_session
from app.accounts.repository import UserRepository
from app.accounts.sessions import Session
from app.claims.repository import Claims
from app.db import get_db
from app.listings import lifecycle
from app.listings.repository import ListingRepository, SqlListingRepository
from app.listings.schemas import (
    BrowsePage,
    BrowseQuery,
    ListingIn,
    ListingOut,
    ListingPage,
    ListingPatch,
    PhotoOut,
)
from app.matching import MatchQueue, get_match_queue
from app.models import Listing, ListingPhoto, User
from app.photos.deps import Photos

log = logging.getLogger("waldo.listings")
router = APIRouter(tags=["listings"])


def get_listings(db: Annotated[AsyncSession, Depends(get_db)]) -> ListingRepository:
    return SqlListingRepository(db)


Repo = Annotated[ListingRepository, Depends(get_listings)]
Matching = Annotated[MatchQueue, Depends(get_match_queue)]
CurrentUser = Annotated[User, Depends(current_user)]

NOT_FOUND = "Listing not found"


def _out(
    listing: Listing, viewer_id: uuid.UUID | None, photos: list[ListingPhoto] = ()
) -> ListingOut:
    out = ListingOut.model_validate(listing, from_attributes=True)
    out.is_owner = viewer_id == listing.owner_id
    out.photos = [PhotoOut.of(p) for p in photos]
    return out


async def _with_photos(listing: Listing, viewer_id: uuid.UUID | None, photos: Photos):
    found = await photos.for_listings([listing.id])
    return _out(listing, viewer_id, found.get(listing.id, []))


def can_view(listing: Listing, viewer_id: uuid.UUID | None) -> bool:
    """Public listings are visible to everyone; anything else only to its owner."""
    return listing.status in lifecycle.PUBLIC or listing.owner_id == viewer_id


Users = Annotated[UserRepository, Depends(get_repo)]


async def visible_to(listing: Listing, session: Session | None, users: UserRepository) -> bool:
    """can_view, plus moderators seeing what they hid or removed. The role is looked up only
    when the plain rule says no, so public pages cost nothing extra."""
    viewer = session.user_id if session else None
    if can_view(listing, viewer):
        return True
    if session is None or listing.status not in lifecycle.MODERATOR_VISIBLE:
        return False
    user = await users.get_by_id(session.user_id)
    return user is not None and user.role in MODERATOR_ROLES


async def owned(repo: ListingRepository, listing_id: uuid.UUID, user: User) -> Listing:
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


@router.get("/listings")
async def browse_listings(
    query: Annotated[BrowseQuery, Query()],
    repo: Repo,
    photos: Photos,
    session: Annotated[Session | None, Depends(optional_session)],
) -> BrowsePage:
    """Public: active listings only, newest first unless a search or sort says otherwise."""
    items, total = await repo.browse(query)
    found = await photos.for_listings([x.id for x in items])
    viewer = session.user_id if session else None
    return BrowsePage(
        items=[_out(x, viewer, found.get(x.id, [])) for x in items],
        total=total,
        page=query.page,
        page_size=query.page_size,
    )


@router.get("/listings/{listing_id}")
async def get_listing(
    listing_id: uuid.UUID,
    repo: Repo,
    photos: Photos,
    session: Annotated[Session | None, Depends(optional_session)],
    users: Users,
) -> ListingOut:
    listing = await repo.get(listing_id)
    viewer = session.user_id if session else None
    if listing is None or not await visible_to(listing, session, users):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return await _with_photos(listing, viewer, photos)


@router.patch("/listings/{listing_id}")
async def edit_listing(
    listing_id: uuid.UUID,
    body: ListingPatch,
    user: CurrentUser,
    repo: Repo,
    photos: Photos,
    matching: Matching,
) -> ListingOut:
    listing = await owned(repo, listing_id, user)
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
    # Category, area and dates are matching signals; a draft is matched when published.
    if changes and listing.status == "active":
        await matching.listing_changed(listing.id)
    return await _with_photos(listing, user.id, photos)


async def _act(
    action: str,
    listing_id: uuid.UUID,
    user: User,
    repo: ListingRepository,
    photos: Photos,
    matching: MatchQueue,
    claims: Claims | None = None,
):
    listing = await owned(repo, listing_id, user)
    try:
        target = lifecycle.check(action, listing.status, lifecycle.OWNER)
    except lifecycle.TransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    # FR-005: a listing needs at least one photo before anyone else can see it.
    if action == "publish" and await photos.count(listing.id) == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add at least one photo before publishing")
    listing = await repo.set_status(listing, target, user.id)
    log.info(
        "listing status changed",
        extra={"listing_id": str(listing.id), "action": action, "status": target},
    )
    # Withdrawn: nobody can act on its claims any more, so they close (ADR-012).
    if target == "closed" and claims is not None:
        await claims.close_open(listing.id, user.id)
    # A listing that leaves active keeps its matches, but they stop being shown.
    if target == "active":
        await matching.listing_changed(listing.id)
    return await _with_photos(listing, user.id, photos)


@router.post("/listings/{listing_id}/publish")
async def publish_listing(
    listing_id: uuid.UUID, user: CurrentUser, repo: Repo, photos: Photos, matching: Matching
) -> ListingOut:
    return await _act("publish", listing_id, user, repo, photos, matching)


@router.post("/listings/{listing_id}/withdraw")
async def withdraw_listing(
    listing_id: uuid.UUID,
    user: CurrentUser,
    repo: Repo,
    photos: Photos,
    matching: Matching,
    claims: Claims,
) -> ListingOut:
    return await _act("withdraw", listing_id, user, repo, photos, matching, claims)


@router.get("/me/listings")
async def my_listings(user: CurrentUser, repo: Repo, photos: Photos) -> ListingPage:
    mine = await repo.list_by_owner(user.id)
    found = await photos.for_listings([x.id for x in mine])
    return ListingPage(items=[_out(x, user.id, found.get(x.id, [])) for x in mine])
