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


Sort = Literal["newest", "oldest", "relevance"]
PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
# Deep pages of a browse are never useful and only cost a large OFFSET.
MAX_PAGE = 500


class BrowseQuery(BaseModel):
    """Filters for browsing public listings (FR-009, FR-010). All optional."""

    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = Field(
        None, description="Words to find in the title, area or description"
    )
    kind: Kind | None = None
    category: Category | None = None
    area: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = Field(
        None, description="Part of the area name, any case"
    )
    from_: datetime | None = Field(
        None, alias="from", description="Listings whose time range ends on or after this"
    )
    to: datetime | None = Field(None, description="Listings whose time range starts by this")
    sort: Sort | None = Field(None, description="Default: relevance with q, newest without")
    page: int = Field(1, ge=1, le=MAX_PAGE)
    page_size: int = Field(PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)

    @model_validator(mode="after")
    def valid(self) -> "BrowseQuery":
        for value in (self.from_, self.to):
            if value is not None and value.tzinfo is None:
                raise ValueError("Dates must include a timezone")
        if self.from_ and self.to and self.from_ > self.to:
            raise ValueError("The start of the date range must be before its end")
        # An empty box in a form arrives as an empty string; it means no filter.
        self.q = self.q or None
        self.area = self.area or None
        if self.sort is None or (self.sort == "relevance" and not self.q):
            self.sort = "relevance" if self.q else "newest"
        return self


class BrowsePage(BaseModel):
    items: list[ListingOut]
    total: int = Field(description="Matching listings across all pages")
    page: int
    page_size: int
