"""Report and moderation bodies (FR-022 to FR-024)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.listings.schemas import ListingOut

Reason = Literal["suspicious", "inappropriate", "duplicate", "incorrect", "other"]
Details = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ReportIn(BaseModel):
    reason: Reason
    details: Details | None = Field(None, description="What is wrong, for the moderators")


class ReportOut(BaseModel):
    id: uuid.UUID
    reason: Reason
    details: str | None
    created_at: datetime


class OwnerOut(BaseModel):
    id: uuid.UUID
    display_name: str
    status: Literal["active", "suspended"]
    # Moderators can suspend users only, so the UI needs to know.
    role: str


class QueueItem(BaseModel):
    listing: ListingOut
    owner: OwnerOut
    reports: list[ReportOut] = Field(description="Open reports, oldest first")


class QueuePage(BaseModel):
    items: list[QueueItem] = Field(description="Listings with open reports, longest waiting first")


class NoteIn(BaseModel):
    note: Note | None = Field(None, description="Why; kept in the audit trail")


class AuditOut(BaseModel):
    id: int
    actor: str = Field(description="The actor's display name, or 'deleted user'")
    action: str
    target_type: str
    target_id: uuid.UUID
    details: dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditOut] = Field(description="Newest first")
