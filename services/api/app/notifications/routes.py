"""The caller's in-app notifications (FR-017)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.deps import current_user
from app.db import get_db
from app.matches.schemas import MyListing
from app.models import User
from app.notifications.repository import NotificationRepository, SqlNotificationRepository
from app.notifications.schemas import MarkRead, NotificationOut, NotificationPage

router = APIRouter(tags=["notifications"])


def get_notifications(db: Annotated[AsyncSession, Depends(get_db)]) -> NotificationRepository:
    return SqlNotificationRepository(db)


Notifications = Annotated[NotificationRepository, Depends(get_notifications)]
CurrentUser = Annotated[User, Depends(current_user)]


@router.get("/me/notifications")
async def my_notifications(user: CurrentUser, notes: Notifications) -> NotificationPage:
    rows = await notes.latest(user.id)
    return NotificationPage(
        items=[
            NotificationOut(
                id=n.id,
                kind=n.kind,
                listing=MyListing(id=listing.id, kind=listing.kind, title=listing.title),
                claim_id=n.claim_id,
                created_at=n.created_at,
                read=n.read_at is not None,
            )
            for n, listing in rows
        ],
        unread=await notes.unread(user.id),
    )


@router.post("/me/notifications/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(body: MarkRead, user: CurrentUser, notes: Notifications) -> Response:
    await notes.mark_read(user.id, body.ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
