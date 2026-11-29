"""Account deletion and session revocation against real Postgres, Redis and
SeaweedFS: the database cascade, the per-user session index, and the photo files."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app import main
from app.accounts.deps import get_redis
from app.accounts.repository import SqlUserRepository
from app.accounts.sessions import SessionStore
from app.db import get_db
from app.listings.repository import SqlListingRepository
from app.photos.repository import SqlPhotoRepository
from app.photos.storage import S3PhotoStore, full_key, get_store, thumb_key
from app.settings import Settings, get_settings
from tests.web import image_bytes

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
FIELDS = {
    "kind": "lost",
    "title": "Grey scarf",
    "description": "Wool scarf with a red stripe, left in the reading room.",
    "category": "clothing",
    "area": "Library",
    "occurred_from": NOW - timedelta(days=2),
    "occurred_to": NOW - timedelta(days=1),
}


@pytest.mark.anyio
async def test_deleting_a_user_cascades_and_keeps_others_history(make_session, database_url):
    async with make_session() as db:
        users = SqlUserRepository(db)
        listings = SqlListingRepository(db)
        photos = SqlPhotoRepository(db)
        alice = await users.create("alice@example.com", "Alice", "hash")
        bob = await users.create("bob@example.com", "Bob", "hash")
        mine = [await listings.create(alice.id, FIELDS), await listings.create(alice.id, FIELDS)]
        theirs = await listings.create(bob.id, FIELDS)
        ids = [uuid.uuid4() for _ in range(3)]
        await photos.add(ids[0], mine[0].id, 800, 600, 1000, 5)
        await photos.add(ids[1], mine[1].id, 800, 600, 1000, 5)
        await photos.add(ids[2], theirs.id, 800, 600, 1000, 5)
        # Alice acted on Bob's listing (later: moderation and claims do this).
        await listings.set_status(theirs, "active", alice.id)
        assert sorted(await photos.ids_owned_by(alice.id)) == sorted(ids[:2])

        await users.delete(alice)

    with psycopg.connect(database_url) as conn:
        def count(sql, *args):
            return conn.execute(sql, args).fetchone()[0]

        assert count("SELECT count(*) FROM users WHERE id = %s", alice.id) == 0
        assert count("SELECT count(*) FROM listings WHERE owner_id = %s", alice.id) == 0
        assert count("SELECT count(*) FROM listing_photos WHERE id = ANY(%s)", ids[:2]) == 0
        assert count("SELECT count(*) FROM listing_photos WHERE id = %s", ids[2]) == 1
        # Bob's history keeps the event; it just no longer names who did it.
        events = conn.execute(
            "SELECT actor_id, to_status FROM listing_events WHERE listing_id = %s ORDER BY id",
            (theirs.id,),
        ).fetchall()
        assert events == [(bob.id, "draft"), (None, "active")]


@pytest.mark.anyio
async def test_session_index_on_real_redis(redis_url):
    redis = Redis.from_url(redis_url)
    try:
        store = SessionStore(redis, ttl_seconds=60)
        alice, bob = uuid.uuid4(), uuid.uuid4()
        laptop, _ = await store.create(alice)
        phone, _ = await store.create(alice)
        tablet, _ = await store.create(alice)
        bobs, _ = await store.create(bob)

        await store.delete(tablet)  # a normal sign-out leaves the index tidy
        assert len(await redis.smembers(f"user-sessions:{alice}")) == 2
        assert await redis.ttl(f"user-sessions:{alice}") > 0

        assert await store.delete_all(alice, keep=laptop) == 1
        assert await store.get(laptop) is not None
        assert await store.get(phone) is None
        assert await store.get(bobs) is not None

        assert await store.delete_all(alice) == 1
        assert await store.get(laptop) is None
        assert await redis.smembers(f"user-sessions:{alice}") == set()
    finally:
        await redis.aclose()


@pytest.fixture
def s3_store():
    if not os.environ.get("S3_ENDPOINT"):
        pytest.skip("S3_ENDPOINT is not set")
    return S3PhotoStore(
        endpoint=os.environ["S3_ENDPOINT"],
        bucket=os.environ["S3_BUCKET"],
        access_key=os.environ["S3_ACCESS_KEY"],
        secret_key=os.environ["S3_SECRET_KEY"],
    )


@pytest.fixture
def client(make_session, redis_url, s3_store):
    async def db():
        async with make_session() as session:
            yield session

    async def redis():
        r = Redis.from_url(redis_url)
        try:
            yield r
        finally:
            await r.aclose()

    main.app.dependency_overrides[get_db] = db
    main.app.dependency_overrides[get_redis] = redis
    main.app.dependency_overrides[get_settings] = lambda: Settings(cookie_secure=False)
    main.app.dependency_overrides[get_store] = lambda: s3_store
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_delete_account_over_http_removes_photo_files(client, s3_store):
    import anyio

    password = "correct horse battery"
    r = client.post(
        "/auth/register",
        json={"email": "leaver@example.com", "password": password, "display_name": "Leaver"},
    )
    csrf = {"X-CSRF-Token": r.json()["csrf_token"]}
    body = {**FIELDS, "occurred_from": FIELDS["occurred_from"].isoformat(),
            "occurred_to": FIELDS["occurred_to"].isoformat()}
    listing = client.post("/listings", json=body, headers=csrf).json()
    files = {"file": ("p.jpg", image_bytes(), "image/jpeg")}
    photo = client.post(f"/listings/{listing['id']}/photos", files=files, headers=csrf).json()
    pid = uuid.UUID(photo["id"])
    assert anyio.run(s3_store.get, full_key(pid)) is not None

    r = client.request("DELETE", "/auth/me", json={"password": password}, headers=csrf)
    assert r.status_code == 204, r.text

    assert anyio.run(s3_store.get, full_key(pid)) is None
    assert anyio.run(s3_store.get, thumb_key(pid)) is None
    assert client.get("/auth/me").status_code == 401
    login = client.post("/auth/login", json={"email": "leaver@example.com", "password": password})
    assert login.status_code == 401
