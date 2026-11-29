"""Photo rows against the real schema, and the S3 store against SeaweedFS."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.accounts.repository import SqlUserRepository
from app.listings.repository import SqlListingRepository
from app.photos.repository import SqlPhotoRepository, TooManyPhotos
from app.photos.storage import S3PhotoStore, StorageError

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
FIELDS = {
    "kind": "lost",
    "title": "Grey backpack",
    "description": "Grey backpack with a laptop sleeve and a broken zip.",
    "category": "bags",
    "area": "Canteen",
    "occurred_from": NOW - timedelta(hours=3),
    "occurred_to": NOW - timedelta(hours=2),
}


async def new_listing(make_session):
    async with make_session() as db:
        owner = await SqlUserRepository(db).create(
            f"{uuid.uuid4().hex[:8]}@example.com", "Owner", "hash"
        )
        return (await SqlListingRepository(db).create(owner.id, FIELDS)).id


@pytest.mark.anyio
async def test_add_count_list_and_delete(make_session):
    listing_id = await new_listing(make_session)
    async with make_session() as db:
        repo = SqlPhotoRepository(db)
        first = await repo.add(uuid.uuid4(), listing_id, 1600, 1200, 250_000, 5)
        second = await repo.add(uuid.uuid4(), listing_id, 800, 600, 90_000, 5)
        assert first.created_at is not None
        assert await repo.count(listing_id) == 2
        grouped = await repo.for_listings([listing_id, uuid.uuid4()])
        assert [p.id for p in grouped[listing_id]] == [first.id, second.id]
        assert await repo.for_listings([]) == {}
        await repo.delete(first)
        assert await repo.get(first.id) is None
        assert await repo.count(listing_id) == 1


@pytest.mark.anyio
async def test_the_limit_holds_under_concurrent_uploads(make_session):
    listing_id = await new_listing(make_session)
    async with make_session() as db:
        repo = SqlPhotoRepository(db)
        for _ in range(4):
            await repo.add(uuid.uuid4(), listing_id, 800, 600, 1000, 5)

    async def add_one():
        async with make_session() as db:
            await SqlPhotoRepository(db).add(uuid.uuid4(), listing_id, 800, 600, 1000, 5)

    # Two uploads race for the last slot; the row lock lets exactly one in.
    results = await asyncio.gather(add_one(), add_one(), return_exceptions=True)
    assert sorted(type(r).__name__ for r in results) == ["NoneType", "TooManyPhotos"]
    async with make_session() as db:
        assert await SqlPhotoRepository(db).count(listing_id) == 5
        with pytest.raises(TooManyPhotos):
            await SqlPhotoRepository(db).add(uuid.uuid4(), listing_id, 800, 600, 1000, 5)


@pytest.mark.anyio
async def test_deleting_a_listing_deletes_its_photos(make_session, database_url):
    listing_id = await new_listing(make_session)
    async with make_session() as db:
        await SqlPhotoRepository(db).add(uuid.uuid4(), listing_id, 800, 600, 1000, 5)
    with psycopg.connect(database_url) as conn:
        conn.execute("DELETE FROM listings WHERE id = %s", (listing_id,))
        assert conn.execute("SELECT count(*) FROM listing_photos").fetchone()[0] == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("width", "height", "size"), [(0, 600, 1000), (800, -1, 1000), (800, 600, 0)]
)
async def test_database_rejects_impossible_photos(make_session, database_url, width, height, size):
    listing_id = await new_listing(make_session)
    with psycopg.connect(database_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO listing_photos (id, listing_id, width, height, size_bytes)"
            " VALUES (gen_random_uuid(), %s, %s, %s, %s)",
            (listing_id, width, height, size),
        )


# The S3 store needs SeaweedFS: `make test-integration` and the CI integration
# stage both provide it, and CI fails the stage if any of these skip.


@pytest.fixture
def s3():
    if not os.environ.get("S3_ENDPOINT"):
        pytest.skip("S3_ENDPOINT is not set")
    return {
        "endpoint": os.environ["S3_ENDPOINT"],
        "bucket": os.environ["S3_BUCKET"],
        "access_key": os.environ["S3_ACCESS_KEY"],
        "secret_key": os.environ["S3_SECRET_KEY"],
    }


@pytest.mark.anyio
async def test_s3_store_round_trip(s3):
    store = S3PhotoStore(**s3)
    key = f"test/{uuid.uuid4()}/full.jpg"
    await store.put(key, b"\xff\xd8 not really a jpeg")
    assert await store.get(key) == b"\xff\xd8 not really a jpeg"
    await store.delete([key, f"test/{uuid.uuid4()}/never-existed.jpg"])
    assert await store.get(key) is None
    await store.delete([])


@pytest.mark.anyio
async def test_s3_store_wraps_errors(s3):
    store = S3PhotoStore(**{**s3, "secret_key": "wrong"})
    with pytest.raises(StorageError):
        await store.put("test/denied.jpg", b"x")
    unreachable = S3PhotoStore(**{**s3, "endpoint": "http://127.0.0.1:9"})
    with pytest.raises(StorageError):
        await unreachable.get("test/anything.jpg")
