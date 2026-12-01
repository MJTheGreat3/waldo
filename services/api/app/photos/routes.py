"""Photo endpoints: upload and delete for owners, and serving with the listing's visibility."""

import asyncio
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from redis.asyncio import Redis

from app.accounts.deps import current_user, get_redis, optional_session
from app.accounts.ratelimit import allow
from app.accounts.sessions import Session
from app.admin import catalog
from app.admin.repository import Admin
from app.listings import lifecycle
from app.listings.routes import Matching, Repo, Users, owned, visible_to
from app.listings.schemas import PhotoOut
from app.models import Listing, ListingPhoto, User
from app.photos import images
from app.photos.deps import Photos
from app.photos.repository import TooManyPhotos
from app.photos.storage import PhotoStore, StorageError, full_key, get_store, thumb_key
from app.settings import Settings, get_settings

log = logging.getLogger("waldo.photos")
router = APIRouter(tags=["photos"])

Store = Annotated[PhotoStore, Depends(get_store)]
CurrentUser = Annotated[User, Depends(current_user)]
STORAGE_DOWN = "Photo storage is unavailable. Try again shortly."
PHOTO_NOT_FOUND = "Photo not found"


def _too_many(limit: int) -> str:
    return f"A listing can have at most {limit} photo{'' if limit == 1 else 's'}"


def _editable(listing: Listing) -> None:
    if listing.status not in lifecycle.EDITABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Photos can't be changed on a listing that is {listing.status.replace('_', ' ')}",
        )


async def _remove_objects(store: PhotoStore, photo_id: uuid.UUID) -> None:
    """Best effort: a leftover object costs space, never exposes anything (its row is gone)."""
    try:
        await store.delete([full_key(photo_id), thumb_key(photo_id)])
    except StorageError:
        log.warning("photo objects left behind", extra={"photo_id": str(photo_id)})


@router.post("/listings/{listing_id}/photos", status_code=status.HTTP_201_CREATED)
async def upload_photo(
    listing_id: uuid.UUID,
    file: UploadFile,
    user: CurrentUser,
    repo: Repo,
    photos: Photos,
    store: Store,
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
    matching: Matching,
    admin: Admin,
) -> PhotoOut:
    listing = await owned(repo, listing_id, user)
    _editable(listing)
    # Admins can change both limits (FR-026); nginx caps a request at 10 MB regardless.
    limits = catalog.effective(await admin.overrides(), settings)
    limit = limits["max_photos_per_listing"]
    max_bytes = limits["max_photo_mb"] * catalog.MB
    if await photos.count(listing.id) >= limit:
        raise HTTPException(status.HTTP_409_CONFLICT, _too_many(limit))
    allowed, retry = await allow(redis, f"photos:{user.id}", settings.photo_uploads_per_hour, 3600)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many uploads. Try again later.",
            headers={"Retry-After": str(retry)},
        )

    # Read one byte past the limit to tell "exactly the limit" from "too big".
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        mb = limits["max_photo_mb"]
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"The photo is too big. Use one under {mb} MB."
        )
    try:
        # Decoding is CPU work; keep it off the event loop.
        processed = await asyncio.to_thread(images.process, data)
    except images.UnsupportedImage as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from None
    except images.InvalidImage as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    photo_id = uuid.uuid4()
    try:
        await store.put(full_key(photo_id), processed.full)
        await store.put(thumb_key(photo_id), processed.thumb)
    except StorageError:
        log.exception("photo upload to storage failed", extra={"listing_id": str(listing.id)})
        await _remove_objects(store, photo_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_DOWN) from None
    try:
        photo = await photos.add(
            photo_id, listing.id, processed.width, processed.height, len(processed.full), limit
        )
    except TooManyPhotos:
        await _remove_objects(store, photo_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT, _too_many(limit)
        ) from None
    except BaseException:
        await _remove_objects(store, photo_id)
        raise
    log.info(
        "photo added",
        extra={"listing_id": str(listing.id), "photo_id": str(photo.id),
               "bytes": photo.size_bytes},
    )
    if listing.status == "active":
        await matching.listing_changed(listing.id)
    return PhotoOut.of(photo)


@router.delete("/listings/{listing_id}/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_photo(
    listing_id: uuid.UUID,
    photo_id: uuid.UUID,
    user: CurrentUser,
    repo: Repo,
    photos: Photos,
    store: Store,
    matching: Matching,
) -> Response:
    listing = await owned(repo, listing_id, user)
    photo = await photos.get(photo_id)
    if photo is None or photo.listing_id != listing.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PHOTO_NOT_FOUND)
    _editable(listing)
    if listing.status != "draft" and await photos.count(listing.id) <= 1:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A published listing needs at least one photo"
        )
    await photos.delete(photo)
    await _remove_objects(store, photo_id)
    log.info("photo deleted", extra={"listing_id": str(listing.id), "photo_id": str(photo_id)})
    if listing.status == "active":
        await matching.listing_changed(listing.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _serve(
    photo_id: uuid.UUID, key: str, repo, photos, store: PhotoStore, session: Session | None, users
) -> Response:
    photo: ListingPhoto | None = await photos.get(photo_id)
    listing = await repo.get(photo.listing_id) if photo else None
    # Same rule as the listing itself; anything not visible is simply not found.
    if photo is None or listing is None or not await visible_to(listing, session, users):
        raise HTTPException(status.HTTP_404_NOT_FOUND, PHOTO_NOT_FOUND)
    try:
        data = await store.get(key)
    except StorageError:
        log.exception("photo read failed", extra={"photo_id": str(photo_id)})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, STORAGE_DOWN) from None
    if data is None:
        log.error("photo object missing", extra={"photo_id": str(photo_id)})
        raise HTTPException(status.HTTP_404_NOT_FOUND, PHOTO_NOT_FOUND)
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            # Private: visibility can change (a withdrawn listing), so no shared caches.
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


Viewer = Annotated[Session | None, Depends(optional_session)]


@router.get("/photos/{photo_id}", response_class=Response)
async def get_photo(
    photo_id: uuid.UUID, repo: Repo, photos: Photos, store: Store, session: Viewer, users: Users
) -> Response:
    return await _serve(photo_id, full_key(photo_id), repo, photos, store, session, users)


@router.get("/photos/{photo_id}/thumb", response_class=Response)
async def get_thumbnail(
    photo_id: uuid.UUID, repo: Repo, photos: Photos, store: Store, session: Viewer, users: Users
) -> Response:
    return await _serve(photo_id, thumb_key(photo_id), repo, photos, store, session, users)
