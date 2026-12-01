"""Report and moderation storage. Routes depend on ModerationRepository so tests can swap it.

A moderation action changes the listing (only if it is still in the status the route
saw), closes the listing's open reports, notifies the owner and writes the audit event,
all in one transaction, like a claim change (ADR-012).
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Protocol

from fastapi import Depends
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.claims.repository import Conflict
from app.claims.rules import OPEN as OPEN_CLAIMS
from app.db import get_db
from app.models import AuditEvent, Claim, Listing, ListingEvent, Notification, Report, User

QUEUE_LIMIT = 50
ALREADY_REPORTED = "You already reported this listing; a moderator will look at it"
AUDIT_LIMIT = 100


@dataclass
class ListingAction:
    listing: Listing
    moderator_id: uuid.UUID
    action: str
    before: str
    after: str
    note: str | None


class ModerationRepository(Protocol):
    async def report(
        self, listing_id: uuid.UUID, reporter_id: uuid.UUID, reason: str, details: str | None
    ) -> Report: ...
    async def queue(self) -> list[tuple[Listing, User, list[Report]]]: ...
    async def status_before_hidden(self, listing_id: uuid.UUID) -> str | None: ...
    async def act(self, change: ListingAction) -> int: ...
    async def dismiss(
        self, listing_id: uuid.UUID, moderator_id: uuid.UUID, note: str | None
    ) -> int: ...
    async def set_user_status(
        self, user: User, status: str, moderator_id: uuid.UUID, note: str | None
    ) -> User: ...
    async def audit_log(
        self, target_id: uuid.UUID | None = None
    ) -> list[tuple[AuditEvent, str | None]]: ...


def _audit(actor_id, action, target_type, target_id, details: dict[str, Any]) -> AuditEvent:
    return AuditEvent(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details={k: v for k, v in details.items() if v is not None},
    )


class SqlModerationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def report(self, listing_id, reporter_id, reason, details):
        report = Report(
            id=uuid.uuid4(),
            listing_id=listing_id,
            reporter_id=reporter_id,
            reason=reason,
            details=details,
            status="open",
        )
        self.session.add(report)
        try:
            await self.session.flush()
        except IntegrityError:
            # reports_one_open_per_reporter
            await self.session.rollback()
            raise Conflict(ALREADY_REPORTED) from None
        await self.session.commit()
        await self.session.refresh(report)
        return report

    async def queue(self):
        waiting = (
            select(Report.listing_id, func.min(Report.created_at).label("since"))
            .where(Report.status == "open")
            .group_by(Report.listing_id)
            .subquery()
        )
        rows = (
            await self.session.execute(
                select(Listing, User)
                .join(waiting, waiting.c.listing_id == Listing.id)
                .join(User, User.id == Listing.owner_id)
                .order_by(waiting.c.since, Listing.id)
                .limit(QUEUE_LIMIT)
            )
        ).all()
        ids = [listing.id for listing, _ in rows]
        reports = (
            await self.session.execute(
                select(Report)
                .where(Report.listing_id.in_(ids), Report.status == "open")
                .order_by(Report.created_at, Report.id)
            )
        ).scalars()
        by_listing: dict[uuid.UUID, list[Report]] = {}
        for r in reports:
            by_listing.setdefault(r.listing_id, []).append(r)
        return [(listing, owner, by_listing.get(listing.id, [])) for listing, owner in rows]

    async def status_before_hidden(self, listing_id):
        return await self.session.scalar(
            select(ListingEvent.from_status)
            .where(ListingEvent.listing_id == listing_id, ListingEvent.to_status == "hidden")
            .order_by(ListingEvent.id.desc())
            .limit(1)
        )

    async def act(self, change):
        listing = change.listing
        try:
            moved = await self.session.execute(
                update(Listing)
                .where(Listing.id == listing.id, Listing.status == change.before)
                .values(status=change.after)
            )
            if moved.rowcount != 1:
                raise Conflict("The listing changed in the meantime; reload it")
            self.session.add(
                ListingEvent(
                    listing_id=listing.id,
                    actor_id=change.moderator_id,
                    from_status=change.before,
                    to_status=change.after,
                )
            )
            closed = await self.session.execute(
                update(Report)
                .where(Report.listing_id == listing.id, Report.status == "open")
                .values(
                    status="actioned",
                    moderator_id=change.moderator_id,
                    resolution=change.action,
                    resolved_at=func.now(),
                )
            )
            # A removed listing is gone for good, so nobody can act on its claims.
            if change.after == "removed":
                claims = await self.session.execute(
                    update(Claim)
                    .where(Claim.listing_id == listing.id, Claim.status.in_(OPEN_CLAIMS))
                    .values(status="closed")
                    .returning(Claim.id, Claim.claimant_id)
                )
                for claim_id, claimant_id in claims.all():
                    self.session.add(
                        Notification(
                            user_id=claimant_id,
                            kind="claim_update",
                            listing_id=listing.id,
                            claim_id=claim_id,
                        )
                    )
            self.session.add(
                Notification(
                    user_id=listing.owner_id, kind="listing_moderated", listing_id=listing.id
                )
            )
            self.session.add(
                _audit(
                    change.moderator_id,
                    f"listing.{change.action}",
                    "listing",
                    listing.id,
                    {
                        "from": change.before,
                        "to": change.after,
                        "reports": closed.rowcount,
                        "note": change.note,
                    },
                )
            )
            await self.session.commit()
        except Conflict:
            await self.session.rollback()
            raise
        # The update set updated_at in the database, which leaves it unloaded on this
        # object; load it now, since an async session cannot do it lazily later.
        await self.session.refresh(listing)
        return closed.rowcount

    async def dismiss(self, listing_id, moderator_id, note):
        closed = await self.session.execute(
            update(Report)
            .where(Report.listing_id == listing_id, Report.status == "open")
            .values(
                status="dismissed",
                moderator_id=moderator_id,
                resolution="dismissed",
                resolved_at=func.now(),
            )
        )
        if closed.rowcount:
            self.session.add(
                _audit(
                    moderator_id,
                    "report.dismiss",
                    "listing",
                    listing_id,
                    {"reports": closed.rowcount, "note": note},
                )
            )
        await self.session.commit()
        return closed.rowcount

    async def set_user_status(self, user, status, moderator_id, note):
        before = user.status
        user.status = status
        action = "user.suspend" if status == "suspended" else "user.reinstate"
        self.session.add(
            _audit(
                moderator_id, action, "user", user.id, {"from": before, "to": status, "note": note}
            )
        )
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def audit_log(self, target_id=None):
        query = (
            select(AuditEvent, User.display_name)
            .outerjoin(User, User.id == AuditEvent.actor_id)
            .order_by(AuditEvent.id.desc())
            .limit(AUDIT_LIMIT)
        )
        if target_id is not None:
            query = query.where(AuditEvent.target_id == target_id)
        return [tuple(row) for row in (await self.session.execute(query)).all()]


def get_moderation(db: Annotated[AsyncSession, Depends(get_db)]) -> ModerationRepository:
    return SqlModerationRepository(db)


Moderation = Annotated[ModerationRepository, Depends(get_moderation)]
