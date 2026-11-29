"""Listing storage. Routes depend on ListingRepository so tests can swap it out."""

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.listings.schemas import BrowseQuery
from app.models import Listing, ListingEvent

# Letters and digits only, so nothing typed in the search box reaches
# to_tsquery as an operator (& | ! ( ) : *).
WORD = re.compile(r"[^\W_]+")
MAX_WORDS = 8
ENGLISH = literal_column("'english'::regconfig")


def prefix_query(text: str) -> str | None:
    """Turn search box text into a tsquery where every word must match, each as
    a prefix so a half-typed word still finds something: 'Blue bott' gives
    'blue:* & bott:*'. None when the text has no words."""
    words = WORD.findall(text.lower())[:MAX_WORDS]
    return " & ".join(f"{word}:*" for word in words) or None


class ListingRepository(Protocol):
    async def create(self, owner_id: uuid.UUID, fields: dict[str, Any]) -> Listing: ...
    async def get(self, listing_id: uuid.UUID) -> Listing | None: ...
    async def update(self, listing: Listing, fields: dict[str, Any]) -> Listing: ...
    async def set_status(
        self, listing: Listing, status: str, actor_id: uuid.UUID | None
    ) -> Listing: ...
    async def list_by_owner(self, owner_id: uuid.UUID) -> list[Listing]: ...
    async def history(self, listing_id: uuid.UUID) -> list[ListingEvent]: ...
    async def browse(self, query: BrowseQuery) -> tuple[list[Listing], int]: ...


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

    async def browse(self, query: BrowseQuery) -> tuple[list[Listing], int]:
        """One page of active listings matching the query, and the total count."""
        where = [Listing.status == "active"]
        if query.kind:
            where.append(Listing.kind == query.kind)
        if query.category:
            where.append(Listing.category == query.category)
        if query.area:
            where.append(Listing.area.icontains(query.area, autoescape=True))
        # Overlap: the listing's time range touches the one asked for.
        if query.from_:
            where.append(Listing.occurred_to >= query.from_)
        if query.to:
            where.append(Listing.occurred_from <= query.to)
        terms = prefix_query(query.q) if query.q else None
        if terms:
            tsquery = func.to_tsquery(ENGLISH, terms)
            # Only stopwords ('the', 'a') leave an empty query, which matches
            # nothing; treat it as no search rather than as no results.
            where.append(or_(func.numnode(tsquery) == 0, Listing.search.op("@@")(tsquery)))

        newest = (Listing.published_at.desc(), Listing.id.desc())
        if query.sort == "oldest":
            order = (Listing.published_at.asc(), Listing.id.asc())
        elif query.sort == "relevance" and terms:
            order = (func.ts_rank_cd(Listing.search, tsquery).desc(), *newest)
        else:
            order = newest

        total = await self.session.scalar(select(func.count()).select_from(Listing).where(*where))
        result = await self.session.execute(
            select(Listing)
            .where(*where)
            .order_by(*order)
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        return list(result.scalars()), total or 0
