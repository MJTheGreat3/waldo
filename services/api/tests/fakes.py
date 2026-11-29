"""In-memory stand-ins so the accounts tests need no Postgres or Redis."""

import uuid
from datetime import UTC, datetime

from app.accounts.repository import EmailTaken
from app.models import Listing, ListingEvent, User


class InMemoryUsers:
    def __init__(self):
        self.users: dict[uuid.UUID, User] = {}

    async def get_by_email(self, email: str) -> User | None:
        return next((u for u in self.users.values() if u.email == email.lower()), None)

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.users.get(user_id)

    async def create(self, email: str, display_name: str, password_hash: str) -> User:
        if await self.get_by_email(email):
            raise EmailTaken(email)
        user = User(
            id=uuid.uuid4(),
            email=email.lower(),
            display_name=display_name,
            password_hash=password_hash,
            role="user",
            created_at=datetime.now(UTC),
        )
        self.users[user.id] = user
        return user

    async def record_login(self, user: User, new_hash: str | None = None) -> None:
        user.last_login_at = datetime.now(UTC)
        if new_hash:
            user.password_hash = new_hash


class InMemoryListings:
    def __init__(self):
        self.listings: dict[uuid.UUID, Listing] = {}
        self.events: list[ListingEvent] = []

    def _event(self, listing, actor_id, from_status, to_status):
        self.events.append(
            ListingEvent(
                id=len(self.events) + 1,
                listing_id=listing.id,
                actor_id=actor_id,
                from_status=from_status,
                to_status=to_status,
                created_at=datetime.now(UTC),
            )
        )

    async def create(self, owner_id, fields):
        now = datetime.now(UTC)
        listing = Listing(
            id=uuid.uuid4(),
            owner_id=owner_id,
            status="draft",
            created_at=now,
            updated_at=now,
            published_at=None,
            **fields,
        )
        self.listings[listing.id] = listing
        self._event(listing, owner_id, None, "draft")
        return listing

    async def get(self, listing_id):
        return self.listings.get(listing_id)

    async def update(self, listing, fields):
        for name, value in fields.items():
            setattr(listing, name, value)
        listing.updated_at = datetime.now(UTC)
        return listing

    async def set_status(self, listing, status, actor_id):
        self._event(listing, actor_id, listing.status, status)
        if status == "active" and listing.published_at is None:
            listing.published_at = datetime.now(UTC)
        listing.status = status
        return listing

    async def list_by_owner(self, owner_id):
        mine = [x for x in self.listings.values() if x.owner_id == owner_id]
        return sorted(mine, key=lambda x: x.created_at, reverse=True)

    async def history(self, listing_id):
        return [e for e in self.events if e.listing_id == listing_id]
