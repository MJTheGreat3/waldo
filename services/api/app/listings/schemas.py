"""Request and response bodies for listings (SRS 4.1)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Kind = Literal["lost", "found"]
Category = Literal[
    "electronics", "id_cards", "keys", "bags", "clothing", "accessories", "books", "other"
]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)
]
# Campus, building or area; never coordinates.
Area = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]

# Clocks differ a little between the browser and the server.
FUTURE_SLACK = timedelta(minutes=10)


def _check_range(occurred_from: datetime | None, occurred_to: datetime | None) -> None:
    for value in (occurred_from, occurred_to):
        if value is not None and value.tzinfo is None:
            raise ValueError("Dates must include a timezone")
    if occurred_from and occurred_to and occurred_from > occurred_to:
        raise ValueError("The start of the date range must be before its end")
    latest = occurred_to or occurred_from
    if latest and latest > datetime.now(UTC) + FUTURE_SLACK:
        raise ValueError("The date cannot be in the future")


class ListingIn(BaseModel):
    kind: Kind
    title: Title
    description: Description
    category: Category
    area: Area
    occurred_from: datetime
    occurred_to: datetime

    @model_validator(mode="after")
    def valid_range(self) -> "ListingIn":
        _check_range(self.occurred_from, self.occurred_to)
        return self


class ListingPatch(BaseModel):
    """Any subset of the editable fields. Kind and status cannot be changed here."""

    title: Title | None = None
    description: Description | None = None
    category: Category | None = None
    area: Area | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None

    @model_validator(mode="after")
    def valid_range(self) -> "ListingPatch":
        _check_range(self.occurred_from, self.occurred_to)
        return self


class PhotoOut(BaseModel):
    id: uuid.UUID
    width: int
    height: int
    # Paths on this api; the frontend reaches them under /api.
    url: str
    thumb_url: str

    @classmethod
    def of(cls, photo) -> "PhotoOut":
        return cls(
            id=photo.id,
            width=photo.width,
            height=photo.height,
            url=f"/photos/{photo.id}",
            thumb_url=f"/photos/{photo.id}/thumb",
        )


class ListingOut(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    kind: Kind
    title: str
    description: str
    category: Category
    area: str
    occurred_from: datetime
    occurred_to: datetime
    status: str
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None
    is_owner: bool = Field(False, description="True when the caller owns the listing")
    photos: list[PhotoOut] = Field(default_factory=list, description="Oldest first")


class ListingPage(BaseModel):
    items: list[ListingOut]
