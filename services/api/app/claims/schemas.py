"""Claim request and response bodies (FR-018 to FR-021)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.matches.schemas import MyListing

Status = Literal[
    "pending", "info_requested", "accepted", "rejected", "withdrawn", "resolved", "closed"
]
Role = Literal["claimant", "owner", "moderator"]
Proof = Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=2000)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ClaimIn(BaseModel):
    proof: Proof = Field(
        description="Private details only the real owner or finder would know. Shown to the "
        "listing's owner and moderators, never publicly."
    )
    match_id: uuid.UUID | None = Field(None, description="The match that led here, if any")


class ActionIn(BaseModel):
    message: Text | None = Field(None, description="Required to ask, answer or send a message")


class MessageOut(BaseModel):
    id: int
    author: Literal["claimant", "owner", "moderator", "deleted"]
    body: str
    created_at: datetime


class ClaimSummary(BaseModel):
    id: uuid.UUID
    status: Status
    role: Role = Field(description="The caller's part in it")
    listing: MyListing = Field(description="The listing claimed")
    created_at: datetime
    updated_at: datetime


class ClaimOut(ClaimSummary):
    proof: str
    claimant_name: str = Field(description="Display name only; no contact details (NFR-009)")
    owner_name: str
    match_id: uuid.UUID | None
    messages: list[MessageOut]
    actions: list[str] = Field(description="What the caller may do next")


class ClaimPage(BaseModel):
    items: list[ClaimSummary] = Field(description="Made by or received by the caller, newest first")
