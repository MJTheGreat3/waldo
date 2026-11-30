"""Match suggestions for owners, and their feedback (FR-015, FR-016)."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.deps import current_user
from app.db import get_db
from app.listings.routes import Repo, _out, owned
from app.matches.repository import MatchRepository, OwnerMatch, SqlMatchRepository
from app.matches.schemas import FeedbackIn, MatchOut, MatchPage, MyListing, Signals
from app.models import User
from app.photos.deps import Photos

log = logging.getLogger("waldo.matches")
router = APIRouter(tags=["matches"])

MATCH_NOT_FOUND = "Match not found"


def get_matches(db: Annotated[AsyncSession, Depends(get_db)]) -> MatchRepository:
    return SqlMatchRepository(db)


Matches = Annotated[MatchRepository, Depends(get_matches)]
CurrentUser = Annotated[User, Depends(current_user)]


async def _page(rows: list[OwnerMatch], photos: Photos) -> MatchPage:
    found = await photos.for_listings([r.other.id for r in rows])
    return MatchPage(
        items=[
            MatchOut(
                id=r.match.id,
                band=r.match.band,
                score=r.match.score,
                signals=Signals(
                    visual=r.match.visual_score,
                    category=r.match.category_score,
                    area=r.match.area_score,
                    time=r.match.time_score,
                ),
                listing=MyListing(id=r.mine.id, kind=r.mine.kind, title=r.mine.title),
                # Never the owner's: the other listing is someone else's.
                other=_out(r.other, None, found.get(r.other.id, [])),
                feedback=r.verdict,
                model_version=r.match.model_version,
                updated_at=r.match.updated_at,
            )
            for r in rows
        ]
    )


@router.get("/me/matches")
async def my_matches(user: CurrentUser, matches: Matches, photos: Photos) -> MatchPage:
    """Suggestions for all of the caller's active listings, best first."""
    return await _page(await matches.for_owner(user.id), photos)


@router.get("/listings/{listing_id}/matches")
async def listing_matches(
    listing_id: uuid.UUID, user: CurrentUser, repo: Repo, matches: Matches, photos: Photos
) -> MatchPage:
    """Suggestions for one of the caller's listings. Anyone else's is not found."""
    listing = await owned(repo, listing_id, user)
    return await _page(await matches.for_owner(user.id, listing.id), photos)


async def _visible(matches: MatchRepository, match_id: uuid.UUID, user: User) -> OwnerMatch:
    row = await matches.get_for_owner(match_id, user.id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, MATCH_NOT_FOUND)
    return row


@router.put("/matches/{match_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def give_feedback(
    match_id: uuid.UUID, body: FeedbackIn, user: CurrentUser, matches: Matches
) -> Response:
    row = await _visible(matches, match_id, user)
    await matches.set_feedback(match_id, user.id, body.verdict)
    log.info(
        "match feedback",
        extra={"match_id": str(match_id), "listing_id": str(row.mine.id), "verdict": body.verdict},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/matches/{match_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def clear_feedback(match_id: uuid.UUID, user: CurrentUser, matches: Matches) -> Response:
    await _visible(matches, match_id, user)
    await matches.clear_feedback(match_id, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
