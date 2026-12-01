"""Claim storage. Routes depend on ClaimRepository so tests can swap it out.

A claim change touches the claim, maybe its listing, its message thread, the
notifications and the audit trail. `apply` does all of it in one transaction, and
updates the claim and the listing only if they are still in the status the route
checked against, so of two people acting at once, the second gets Conflict.
"""

import uuid
from dataclasses import dataclass, field
from typing import Annotated, Any, Protocol

from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.claims.rules import OPEN
from app.db import get_db
from app.models import (
    AuditEvent,
    Claim,
    ClaimMessage,
    Listing,
    ListingEvent,
    Notification,
    User,
)


class Conflict(Exception):
    """The claim or listing changed under us, or a unique rule would break."""


@dataclass
class Change:
    claim: Claim
    actor_id: uuid.UUID
    action: str
    status: str
    # (from, to) for the listing, if it moves too.
    listing_status: tuple[str, str] | None = None
    message: str | None = None
    notify: list[uuid.UUID] = field(default_factory=list)
    audit: dict[str, Any] | None = None
    # Resolving closes every other open claim on the listing.
    close_others: bool = False


class ClaimRepository(Protocol):
    async def create(
        self, listing: Listing, claimant_id: uuid.UUID, proof: str, match_id: uuid.UUID | None
    ) -> Claim: ...
    async def get(self, claim_id: uuid.UUID) -> tuple[Claim, Listing] | None: ...
    async def messages(self, claim_id: uuid.UUID) -> list[ClaimMessage]: ...
    async def names(self, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]: ...
    async def for_user(self, user_id: uuid.UUID) -> list[tuple[Claim, Listing]]: ...
    async def apply(self, change: Change) -> Claim: ...
    async def close_open(self, listing_id: uuid.UUID, actor_id: uuid.UUID | None) -> int: ...
    async def release_for_claimant(self, user_id: uuid.UUID) -> int: ...
    async def audit(
        self,
        actor_id: uuid.UUID | None,
        action: str,
        target_type: str,
        target_id: uuid.UUID,
        details: dict[str, Any],
    ) -> None: ...


def _notes(user_ids, kind, listing_id, claim_id):
    return [
        Notification(user_id=u, kind=kind, listing_id=listing_id, claim_id=claim_id)
        for u in dict.fromkeys(user_ids)
    ]


class SqlClaimRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, listing, claimant_id, proof, match_id):
        claim = Claim(
            id=uuid.uuid4(),
            listing_id=listing.id,
            claimant_id=claimant_id,
            match_id=match_id,
            status="pending",
            proof=proof,
        )
        self.session.add(claim)
        try:
            await self.session.flush()
        except IntegrityError:
            # claims_one_open_per_claimant
            await self.session.rollback()
            raise Conflict("You already have an open claim on this listing") from None
        self.session.add_all(_notes([listing.owner_id], "claim_received", listing.id, claim.id))
        self.session.add(
            AuditEvent(
                actor_id=claimant_id,
                action="claim.create",
                target_type="claim",
                target_id=claim.id,
                details={"listing_id": str(listing.id)},
            )
        )
        await self.session.commit()
        await self.session.refresh(claim)
        return claim

    async def get(self, claim_id):
        row = (
            await self.session.execute(
                select(Claim, Listing)
                .join(Listing, Listing.id == Claim.listing_id)
                .where(Claim.id == claim_id)
            )
        ).first()
        return tuple(row) if row else None

    async def messages(self, claim_id):
        result = await self.session.execute(
            select(ClaimMessage).where(ClaimMessage.claim_id == claim_id).order_by(ClaimMessage.id)
        )
        return list(result.scalars())

    async def names(self, user_ids):
        if not user_ids:
            return {}
        result = await self.session.execute(
            select(User.id, User.display_name).where(User.id.in_(user_ids))
        )
        return dict(result.all())

    async def for_user(self, user_id):
        result = await self.session.execute(
            select(Claim, Listing)
            .join(Listing, Listing.id == Claim.listing_id)
            .where((Claim.claimant_id == user_id) | (Listing.owner_id == user_id))
            .order_by(Claim.updated_at.desc(), Claim.id)
            .limit(100)
        )
        return [tuple(row) for row in result.all()]

    async def apply(self, change):
        claim = change.claim
        try:
            moved = await self.session.execute(
                update(Claim)
                .where(Claim.id == claim.id, Claim.status == claim.status)
                .values(status=change.status)
            )
            if moved.rowcount != 1:
                raise Conflict("The claim changed in the meantime; reload it")
            if change.listing_status:
                before, after = change.listing_status
                moved = await self.session.execute(
                    update(Listing)
                    .where(Listing.id == claim.listing_id, Listing.status == before)
                    .values(status=after)
                )
                if moved.rowcount != 1:
                    raise Conflict("The listing changed in the meantime; reload it")
                self.session.add(
                    ListingEvent(
                        listing_id=claim.listing_id,
                        actor_id=change.actor_id,
                        from_status=before,
                        to_status=after,
                    )
                )
            if change.message:
                self.session.add(
                    ClaimMessage(claim_id=claim.id, author_id=change.actor_id, body=change.message)
                )
            notify = list(change.notify)
            if change.close_others:
                others = await self.session.execute(
                    update(Claim)
                    .where(
                        Claim.listing_id == claim.listing_id,
                        Claim.id != claim.id,
                        Claim.status.in_(OPEN),
                    )
                    .values(status="closed")
                    .returning(Claim.id, Claim.claimant_id)
                )
                for other_id, claimant_id in others.all():
                    self.session.add_all(
                        _notes([claimant_id], "claim_update", claim.listing_id, other_id)
                    )
            self.session.add_all(_notes(notify, "claim_update", claim.listing_id, claim.id))
            if change.audit is not None:
                self.session.add(
                    AuditEvent(
                        actor_id=change.actor_id,
                        action=f"claim.{change.action}",
                        target_type="claim",
                        target_id=claim.id,
                        details=change.audit,
                    )
                )
            await self.session.commit()
        except IntegrityError:
            # claims_one_accepted_per_listing
            await self.session.rollback()
            raise Conflict("Another claim on this listing was accepted") from None
        except Conflict:
            await self.session.rollback()
            raise
        await self.session.refresh(claim)
        return claim

    async def close_open(self, listing_id, actor_id):
        """The listing was withdrawn or removed: its open claims close, and their
        claimants hear about it."""
        closed = await self.session.execute(
            update(Claim)
            .where(Claim.listing_id == listing_id, Claim.status.in_(OPEN))
            .values(status="closed")
            .returning(Claim.id, Claim.claimant_id)
        )
        rows = closed.all()
        for claim_id, claimant_id in rows:
            self.session.add_all(_notes([claimant_id], "claim_update", listing_id, claim_id))
        await self.session.commit()
        return len(rows)

    async def release_for_claimant(self, user_id):
        """Before an account is deleted: listings held by its accepted claims go back
        to active, since the claims are about to disappear with it."""
        held = await self.session.execute(
            select(Listing.id)
            .join(Claim, Claim.listing_id == Listing.id)
            .where(
                Claim.claimant_id == user_id,
                Claim.status == "accepted",
                Listing.status == "claim_pending",
            )
        )
        listing_ids = list(held.scalars())
        if listing_ids:
            await self.session.execute(
                update(Listing).where(Listing.id.in_(listing_ids)).values(status="active")
            )
            self.session.add_all(
                ListingEvent(
                    listing_id=i, actor_id=None, from_status="claim_pending", to_status="active"
                )
                for i in listing_ids
            )
            await self.session.commit()
        return len(listing_ids)

    async def audit(self, actor_id, action, target_type, target_id, details):
        self.session.add(
            AuditEvent(
                actor_id=actor_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details,
            )
        )
        await self.session.commit()


def get_claims(db: Annotated[AsyncSession, Depends(get_db)]) -> ClaimRepository:
    return SqlClaimRepository(db)


Claims = Annotated[ClaimRepository, Depends(get_claims)]
