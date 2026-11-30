"""In-memory stand-ins so the accounts tests need no Postgres or Redis."""

import uuid
from datetime import UTC, datetime, timedelta

from app.accounts.repository import EmailTaken
from app.listings.repository import MAX_WORDS, WORD
from app.matches.repository import OwnerMatch
from app.models import Listing, ListingEvent, ListingPhoto, Match, Notification, User
from app.photos.repository import TooManyPhotos
from app.photos.storage import StorageError


class InMemoryUsers:
    def __init__(self):
        self.users: dict[uuid.UUID, User] = {}
        # Called with the user id after a delete, to mimic ON DELETE CASCADE.
        self.on_delete: list = []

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

    async def update(self, user, *, display_name=None, password_hash=None):
        if display_name is not None:
            user.display_name = display_name
        if password_hash is not None:
            user.password_hash = password_hash
        return user

    async def delete(self, user):
        """Removes the user only. Tests that need the cascade give `on_delete`."""
        self.users.pop(user.id, None)
        for hook in self.on_delete:
            hook(user.id)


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

    async def browse(self, query):
        """The SQL browse without stemming or ranking: every word must start a
        word in the title, area or description."""
        words = WORD.findall(query.q.lower())[:MAX_WORDS] if query.q else []

        def matches(x):
            text = set(WORD.findall(f"{x.title} {x.area} {x.description}".lower()))
            return (
                x.status == "active"
                and (not query.kind or x.kind == query.kind)
                and (not query.category or x.category == query.category)
                and (not query.area or query.area.lower() in x.area.lower())
                and (not query.from_ or x.occurred_to >= query.from_)
                and (not query.to or x.occurred_from <= query.to)
                and all(any(t.startswith(w) for t in text) for w in words)
            )

        found = sorted(
            filter(matches, self.listings.values()),
            key=lambda x: (x.published_at, x.id),
            reverse=query.sort != "oldest",
        )
        start = (query.page - 1) * query.page_size
        return found[start : start + query.page_size], len(found)


class InMemoryPhotos:
    def __init__(self, listings: "InMemoryListings | None" = None):
        self.photos: dict[uuid.UUID, ListingPhoto] = {}
        # Which listing belongs to whom, for ids_owned_by.
        self.listings = listings

    async def add(self, photo_id, listing_id, width, height, size_bytes, limit):
        if await self.count(listing_id) >= limit:
            raise TooManyPhotos(listing_id)
        photo = ListingPhoto(
            id=photo_id, listing_id=listing_id, width=width, height=height,
            size_bytes=size_bytes, created_at=datetime.now(UTC),
        )
        self.photos[photo.id] = photo
        return photo

    async def get(self, photo_id):
        return self.photos.get(photo_id)

    async def count(self, listing_id):
        return sum(1 for p in self.photos.values() if p.listing_id == listing_id)

    async def for_listings(self, listing_ids):
        grouped = {}
        for photo in sorted(self.photos.values(), key=lambda p: p.created_at):
            if photo.listing_id in listing_ids:
                grouped.setdefault(photo.listing_id, []).append(photo)
        return grouped

    async def delete(self, photo):
        self.photos.pop(photo.id, None)

    async def ids_owned_by(self, owner_id):
        owned = {x.id for x in self.listings.listings.values() if x.owner_id == owner_id}
        return [p.id for p in self.photos.values() if p.listing_id in owned]


class InMemoryStore:
    """Object storage in a dict. Set `broken` to make every call fail."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.broken = False

    def _check(self):
        if self.broken:
            raise StorageError("storage is down")

    async def put(self, key, data):
        self._check()
        self.objects[key] = data

    async def get(self, key):
        self._check()
        return self.objects.get(key)

    async def delete(self, keys):
        self._check()
        for key in keys:
            self.objects.pop(key, None)


class RecordingMatchQueue:
    """Records the listings queued for matching, in order."""

    def __init__(self):
        self.queued: list[uuid.UUID] = []

    async def listing_changed(self, listing_id: uuid.UUID) -> None:
        self.queued.append(listing_id)


class InMemoryMatches:
    """The SQL rules: owners only, both listings active, best score first."""

    def __init__(self, listings: InMemoryListings):
        self.listings = listings
        self.matches: dict[uuid.UUID, Match] = {}
        self.feedback: dict[tuple[uuid.UUID, uuid.UUID], str] = {}

    def add(self, lost_id, found_id, band="high", score=0.8, visual=0.9):
        now = datetime.now(UTC)
        match = Match(
            id=uuid.uuid4(), lost_listing_id=lost_id, found_listing_id=found_id,
            visual_score=visual, category_score=1.0, area_score=0.5, time_score=1.0,
            score=score, band=band, model_version="test-1", created_at=now, updated_at=now,
        )
        self.matches[match.id] = match
        return match

    def _rows(self, owner_id):
        rows = []
        for m in self.matches.values():
            lost = self.listings.listings.get(m.lost_listing_id)
            found = self.listings.listings.get(m.found_listing_id)
            if not lost or not found or lost.status != "active" or found.status != "active":
                continue
            verdict = self.feedback.get((m.id, owner_id))
            if lost.owner_id == owner_id:
                rows.append(OwnerMatch(m, lost, found, verdict))
            elif found.owner_id == owner_id:
                rows.append(OwnerMatch(m, found, lost, verdict))
        return sorted(rows, key=lambda r: (-r.match.score, str(r.match.id)))

    async def for_owner(self, owner_id, listing_id=None):
        return [r for r in self._rows(owner_id) if listing_id is None or r.mine.id == listing_id]

    async def get_for_owner(self, match_id, owner_id):
        return next((r for r in self._rows(owner_id) if r.match.id == match_id), None)

    async def set_feedback(self, match_id, user_id, verdict):
        self.feedback[(match_id, user_id)] = verdict

    async def clear_feedback(self, match_id, user_id):
        self.feedback.pop((match_id, user_id), None)


class InMemoryNotifications:
    """What the worker writes, and the SQL reads: newest first, the user's own only."""

    def __init__(self, listings: InMemoryListings):
        self.listings = listings
        self.items: list[Notification] = []

    def add(self, user_id, listing_id, minutes_ago=0):
        n = Notification(
            id=uuid.uuid4(), user_id=user_id, kind="strong_match", listing_id=listing_id,
            match_id=None, created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
            read_at=None,
        )
        self.items.append(n)
        return n

    def _mine(self, user_id):
        return [
            n for n in self.items
            if n.user_id == user_id and n.listing_id in self.listings.listings
        ]

    async def latest(self, user_id):
        mine = sorted(self._mine(user_id), key=lambda n: n.created_at, reverse=True)[:50]
        return [(n, self.listings.listings[n.listing_id]) for n in mine]

    async def unread(self, user_id):
        return sum(1 for n in self._mine(user_id) if n.read_at is None)

    async def mark_read(self, user_id, ids):
        changed = 0
        for n in self._mine(user_id):
            if n.read_at is None and (ids is None or n.id in ids):
                n.read_at = datetime.now(UTC)
                changed += 1
        return changed
