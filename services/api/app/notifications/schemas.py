"""Notification bodies (FR-017)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.matches.schemas import MyListing


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: Literal["strong_match"]
    listing: MyListing = Field(description="The caller's listing it is about")
    created_at: datetime
    read: bool


class NotificationPage(BaseModel):
    items: list[NotificationOut] = Field(description="Newest first, at most 50")
    unread: int = Field(description="Unread notifications in total")


class MarkRead(BaseModel):
    ids: list[uuid.UUID] | None = Field(
        None, max_length=100, description="The ones to mark read; leave out for all of them"
    )
