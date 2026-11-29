"""Photo rows. Routes depend on PhotoRepository so tests can swap it out."""

import uuid
from collections import defaultdict
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, ListingPhoto


class TooManyPhotos(Exception):
    pass


class PhotoRepository(Protocol):
    async def add(
        self, photo_id: uuid.UUID, listing_id: uuid.UUID, width: int, height: int,
        size_bytes: int, limit: int,
    ) -> ListingPhoto: ...
    async def get(self, photo_id: uuid.UUID) -> ListingPhoto | None: ...
    async def count(self, listing_id: uuid.UUID) -> int: ...
    async def for_listings(
        self, listing_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[ListingPhoto]]: ...
    async def delete(self, photo: ListingPhoto) -> None: ...
    async def ids_owned_by(self, owner_id: uuid.UUID) -> list[uuid.UUID]: ...


class SqlPhotoRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, photo_id, listing_id, width, height, size_bytes, limit):
        # Lock the listing row so two uploads at once can't both pass the count.
        await self.session.execute(
            select(Listing.id).where(Listing.id == listing_id).with_for_update()
        )
        if await self.count(listing_id) >= limit:
            await self.session.rollback()
            raise TooManyPhotos(listing_id)
        photo = ListingPhoto(
            id=photo_id, listing_id=listing_id, width=width, height=height,
            size_bytes=size_bytes,
        )
        self.session.add(photo)
        await self.session.commit()
        await self.session.refresh(photo)
        return photo

    async def get(self, photo_id):
        return await self.session.get(ListingPhoto, photo_id)

    async def count(self, listing_id):
        result = await self.session.execute(
            select(func.count()).select_from(ListingPhoto)
            .where(ListingPhoto.listing_id == listing_id)
        )
        return result.scalar_one()

    async def for_listings(self, listing_ids):
        grouped: dict[uuid.UUID, list[ListingPhoto]] = defaultdict(list)
        if listing_ids:
            result = await self.session.execute(
                select(ListingPhoto)
                .where(ListingPhoto.listing_id.in_(listing_ids))
                .order_by(ListingPhoto.created_at, ListingPhoto.id)
            )
            for photo in result.scalars():
                grouped[photo.listing_id].append(photo)
        return grouped

    async def delete(self, photo):
        await self.session.delete(photo)
        await self.session.commit()

    async def ids_owned_by(self, owner_id):
        """Every photo on every listing of one owner, whatever the listing's status."""
        result = await self.session.execute(
            select(ListingPhoto.id)
            .join(Listing, Listing.id == ListingPhoto.listing_id)
            .where(Listing.owner_id == owner_id)
        )
        return list(result.scalars())
