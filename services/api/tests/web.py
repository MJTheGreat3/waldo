"""Shared helpers for the endpoint tests: an in-memory backend, a signed-in
browser and test images. Fixtures built on these live in conftest.py."""

import io
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.settings import Settings
from tests.fakes import (
    InMemoryAdmin,
    InMemoryClaims,
    InMemoryListings,
    InMemoryMatches,
    InMemoryModeration,
    InMemoryNotifications,
    InMemoryPhotos,
    InMemoryStore,
    InMemoryUsers,
    RecordingMatchQueue,
)

NOW = datetime.now(UTC)
LOST_BOTTLE = {
    "kind": "lost",
    "title": "Blue water bottle",
    "description": "Steel bottle with a dented lid, left near the library.",
    "category": "accessories",
    "area": "Library, ground floor",
    "occurred_from": (NOW - timedelta(days=2)).isoformat(),
    "occurred_to": (NOW - timedelta(days=1)).isoformat(),
}


@dataclass
class Backend:
    """Everything the api talks to, in memory. Tests may replace `settings`."""

    users: InMemoryUsers = field(default_factory=InMemoryUsers)
    listings: InMemoryListings = field(default_factory=InMemoryListings)
    photos: InMemoryPhotos = field(default_factory=InMemoryPhotos)
    store: InMemoryStore = field(default_factory=InMemoryStore)
    redis: FakeAsyncRedis = field(default_factory=FakeAsyncRedis)
    matching: RecordingMatchQueue = field(default_factory=RecordingMatchQueue)
    matches: InMemoryMatches = field(init=False)
    notifications: InMemoryNotifications = field(init=False)
    claims: InMemoryClaims = field(init=False)
    moderation: InMemoryModeration = field(init=False)
    admin: InMemoryAdmin = field(init=False)
    settings: Settings = field(default_factory=lambda: Settings(cookie_secure=False))

    def __post_init__(self):
        self.photos.listings = self.listings
        self.matches = InMemoryMatches(self.listings)
        self.notifications = InMemoryNotifications(self.listings)
        self.claims = InMemoryClaims(self.listings, self.users, self.notifications)
        self.admin = InMemoryAdmin(self.users, self.claims)
        self.moderation = InMemoryModeration(
            self.listings, self.users, self.notifications, self.claims
        )
        self.users.on_delete.append(self._cascade)

    def _cascade(self, user_id):
        """What ON DELETE CASCADE does in Postgres: listings and their photos go."""
        gone = {x.id for x in self.listings.listings.values() if x.owner_id == user_id}
        for listing_id in gone:
            del self.listings.listings[listing_id]
        for photo_id in [p.id for p in self.photos.photos.values() if p.listing_id in gone]:
            del self.photos.photos[photo_id]
        # Claims go with their claimant and with their listing.
        for claim_id in [
            c.id for c in self.claims.claims.values()
            if c.claimant_id == user_id or c.listing_id in gone
        ]:
            del self.claims.claims[claim_id]


def image_bytes(fmt="JPEG", size=(800, 600), mode="RGB", color=(30, 90, 200), **save) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, fmt, **save)
    return out.getvalue()


class Browser:
    """A signed-in client that sends its CSRF token like the frontend does."""

    def __init__(self, name: str, backend: Backend):
        self.backend = backend
        self.client = TestClient(main.app)
        r = self.client.post(
            "/auth/register",
            json={"email": f"{name}@example.com", "password": "correct horse battery",
                  "display_name": name.title()},
        )
        assert r.status_code == 201, r.text
        self.user_id = r.json()["user"]["id"]
        self.csrf = r.json()["csrf_token"]

    @property
    def _headers(self):
        return {"X-CSRF-Token": self.csrf}

    def get(self, path):
        return self.client.get(path)

    def post(self, path, json=None):
        return self.client.post(path, json=json, headers=self._headers)

    def patch(self, path, json):
        return self.client.patch(path, json=json, headers=self._headers)

    def put(self, path, json):
        return self.client.put(path, json=json, headers=self._headers)

    def delete(self, path, json=None):
        return self.client.request("DELETE", path, json=json, headers=self._headers)

    def upload(self, listing_id, data=None, filename="photo.jpg", content_type="image/jpeg"):
        data = image_bytes() if data is None else data
        return self.client.post(
            f"/listings/{listing_id}/photos",
            files={"file": (filename, data, content_type)},
            headers=self._headers,
        )


def create(browser: Browser, photo=True, **overrides) -> dict:
    """A new draft. With `photo`, a photo row is added directly (uploads are
    tested in test_photos.py), so the draft can be published."""
    r = browser.post("/listings", json={**LOST_BOTTLE, **overrides})
    assert r.status_code == 201, r.text
    if photo:
        listing_id = uuid.UUID(r.json()["id"])
        anyio.run(browser.backend.photos.add, uuid.uuid4(), listing_id, 800, 600, 1000, 5)
    return r.json()
