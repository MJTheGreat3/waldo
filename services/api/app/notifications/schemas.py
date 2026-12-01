"""Notification bodies (FR-017)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.matches.schemas import MyListing


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: Literal["strong_match", "claim_received", "claim_update", "listing_moderated"]
    listing: MyListing = Field(
        description="The listing it is about: the caller's own, or for a claimant the one claimed"
    )
    claim_id: uuid.UUID | None = Field(None, description="For claim notifications")
    created_at: datetime
    read: bool


class NotificationPage(BaseModel):
    items: list[NotificationOut] = Field(description="Newest first, at most 50")
    unread: int = Field(description="Unread notifications in total")


class MarkRead(BaseModel):
    ids: list[uuid.UUID] | None = Field(
        None, max_length=100, description="The ones to mark read; leave out for all of them"
    )
