"""Listing storage. Routes depend on ListingRepository so tests can swap it out."""

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, ListingEvent


class ListingRepository(Protocol):
    async def create(self, owner_id: uuid.UUID, fields: dict[str, Any]) -> Listing: ...
    async def get(self, listing_id: uuid.UUID) -> Listing | None: ...
    async def update(self, listing: Listing, fields: dict[str, Any]) -> Listing: ...
    async def set_status(
        self, listing: Listing, status: str, actor_id: uuid.UUID | None
    ) -> Listing: ...
    async def list_by_owner(self, owner_id: uuid.UUID) -> list[Listing]: ...
    async def history(self, listing_id: uuid.UUID) -> list[ListingEvent]: ...


class SqlListingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, owner_id: uuid.UUID, fields: dict[str, Any]) -> Listing:
        listing = Listing(id=uuid.uuid4(), owner_id=owner_id, status="draft", **fields)
        self.session.add(listing)
        # Flush first so the event's foreign key has a row to point at.
        await self.session.flush()
        self.session.add(
            ListingEvent(listing_id=listing.id, actor_id=owner_id, to_status="draft")
        )
        await self.session.commit()
        await self.session.refresh(listing)
        return listing

    async def get(self, listing_id: uuid.UUID) -> Listing | None:
        return await self.session.get(Listing, listing_id)

    async def update(self, listing: Listing, fields: dict[str, Any]) -> Listing:
        for name, value in fields.items():
            setattr(listing, name, value)
        await self.session.commit()
        await self.session.refresh(listing)
        return listing

    async def set_status(
        self, listing: Listing, status: str, actor_id: uuid.UUID | None
    ) -> Listing:
        self.session.add(
            ListingEvent(
                listing_id=listing.id,
                actor_id=actor_id,
                from_status=listing.status,
                to_status=status,
            )
        )
        if status == "active" and listing.published_at is None:
            listing.published_at = datetime.now(UTC)
        listing.status = status
        await self.session.commit()
        await self.session.refresh(listing)
        return listing

    async def list_by_owner(self, owner_id: uuid.UUID) -> list[Listing]:
        result = await self.session.execute(
            select(Listing)
            .where(Listing.owner_id == owner_id)
            .order_by(Listing.created_at.desc())
        )
        return list(result.scalars())

    async def history(self, listing_id: uuid.UUID) -> list[ListingEvent]:
        result = await self.session.execute(
            select(ListingEvent)
            .where(ListingEvent.listing_id == listing_id)
            .order_by(ListingEvent.id)
        )
        return list(result.scalars())
