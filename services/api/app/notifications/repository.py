"""Reading and marking a user's notifications. The worker writes them."""

import uuid
from typing import Protocol

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, Notification

# Older ones are kept but not listed; a user never needs more than this at once.
LIMIT = 50


class NotificationRepository(Protocol):
    async def latest(self, user_id: uuid.UUID) -> list[tuple[Notification, Listing]]: ...
    async def unread(self, user_id: uuid.UUID) -> int: ...
    async def mark_read(self, user_id: uuid.UUID, ids: list[uuid.UUID] | None) -> int: ...


class SqlNotificationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def latest(self, user_id):
        result = await self.session.execute(
            select(Notification, Listing)
            .join(Listing, Listing.id == Notification.listing_id)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc(), Notification.id)
            .limit(LIMIT)
        )
        return [tuple(row) for row in result.all()]

    async def unread(self, user_id):
        result = await self.session.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        )
        return result.scalar_one()

    async def mark_read(self, user_id, ids):
        """Marks the given ones (or all) read; only the user's own, and only once."""
        statement = (
            update(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
            .values(read_at=func.now())
        )
        if ids is not None:
            statement = statement.where(Notification.id.in_(ids))
        result = await self.session.execute(statement)
        await self.session.commit()
        return result.rowcount
