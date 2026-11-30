"""Reading matches and recording feedback.

A match is shown only to the owners of its two listings, and only while both
listings are active (FR-015). Each owner sees it from their own listing's side:
`mine` is theirs, `other` is the listing it may be.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Listing, Match, MatchFeedback


@dataclass
class OwnerMatch:
    match: Match
    mine: Listing
    other: Listing
    verdict: str | None


class MatchRepository(Protocol):
    async def for_owner(
        self, owner_id: uuid.UUID, listing_id: uuid.UUID | None = None
    ) -> list[OwnerMatch]: ...
    async def get_for_owner(
        self, match_id: uuid.UUID, owner_id: uuid.UUID
    ) -> OwnerMatch | None: ...
    async def set_feedback(self, match_id: uuid.UUID, user_id: uuid.UUID, verdict: str) -> None: ...
    async def clear_feedback(self, match_id: uuid.UUID, user_id: uuid.UUID) -> None: ...


class SqlMatchRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def _query(self, owner_id, *where):
        lost = aliased(Listing)
        found = aliased(Listing)
        mine_is_lost = lost.owner_id == owner_id
        statement = (
            select(Match, lost, found, MatchFeedback.verdict)
            .join(lost, lost.id == Match.lost_listing_id)
            .join(found, found.id == Match.found_listing_id)
            .outerjoin(
                MatchFeedback,
                and_(MatchFeedback.match_id == Match.id, MatchFeedback.user_id == owner_id),
            )
            .where(
                or_(mine_is_lost, found.owner_id == owner_id),
                lost.status == "active",
                found.status == "active",
                *[w(lost, found) for w in where],
            )
            .order_by(Match.score.desc(), Match.id)
        )
        rows = (await self.session.execute(statement)).all()
        return [
            OwnerMatch(m, lo, fo, v) if lo.owner_id == owner_id else OwnerMatch(m, fo, lo, v)
            for m, lo, fo, v in rows
        ]

    async def for_owner(self, owner_id, listing_id=None):
        if listing_id is None:
            return await self._query(owner_id)
        return await self._query(
            owner_id,
            lambda lost, found: or_(
                and_(lost.id == listing_id, lost.owner_id == owner_id),
                and_(found.id == listing_id, found.owner_id == owner_id),
            ),
        )

    async def get_for_owner(self, match_id, owner_id):
        rows = await self._query(owner_id, lambda lost, found: Match.id == match_id)
        return rows[0] if rows else None

    async def set_feedback(self, match_id, user_id, verdict):
        statement = insert(MatchFeedback).values(
            match_id=match_id, user_id=user_id, verdict=verdict
        )
        statement = statement.on_conflict_do_update(
            index_elements=["match_id", "user_id"],
            set_={"verdict": verdict, "updated_at": statement.excluded.updated_at},
        )
        await self.session.execute(statement)
        await self.session.commit()

    async def clear_feedback(self, match_id, user_id):
        await self.session.execute(
            delete(MatchFeedback).where(
                MatchFeedback.match_id == match_id, MatchFeedback.user_id == user_id
            )
        )
        await self.session.commit()
