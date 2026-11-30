"""Response and request bodies for matches (FR-013 to FR-016)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.listings.schemas import Kind, ListingOut

Band = Literal["high", "medium", "low"]
Verdict = Literal["helpful", "not_helpful", "confirmed"]


class Signals(BaseModel):
    """Each 0..1. The UI explains them in words; none is a certainty (AC-06)."""

    visual: float = Field(description="How alike the closest pair of photos looks")
    category: float = Field(description="1 when both listings have the same category")
    area: float = Field(description="Share of area words in common")
    time: float = Field(description="1 when found during or soon after the loss window")


class MyListing(BaseModel):
    id: uuid.UUID
    kind: Kind
    title: str


class MatchOut(BaseModel):
    id: uuid.UUID
    band: Band
    score: float
    signals: Signals
    listing: MyListing = Field(description="The caller's listing")
    other: ListingOut = Field(description="The listing it may be, with its photos")
    feedback: Verdict | None = Field(None, description="The caller's verdict, if any")
    model_version: str
    updated_at: datetime


class MatchPage(BaseModel):
    items: list[MatchOut]


class FeedbackIn(BaseModel):
    verdict: Verdict
