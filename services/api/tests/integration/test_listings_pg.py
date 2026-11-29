"""Listings against the real schema."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app import main
from app.accounts.deps import get_redis
from app.accounts.repository import SqlUserRepository
from app.db import get_db
from app.listings.repository import SqlListingRepository
from app.photos.storage import get_store
from app.settings import Settings, get_settings
from tests.fakes import InMemoryStore
from tests.web import image_bytes

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
FIELDS = {
    "kind": "found",
    "title": "Black umbrella",
    "description": "Folding umbrella with a wooden handle, found after the lecture.",
    "category": "accessories",
    "area": "Lecture hall B",
    "occurred_from": NOW - timedelta(hours=5),
    "occurred_to": NOW - timedelta(hours=4),
}


@pytest.mark.anyio
async def test_create_and_change_status_records_history(make_session):
    async with make_session() as db:
        owner = await SqlUserRepository(db).create("finder@example.com", "Finder", "hash")
        repo = SqlListingRepository(db)
        listing = await repo.create(owner.id, FIELDS)
        assert listing.status == "draft"
        assert listing.created_at is not None
        await repo.set_status(listing, "active", owner.id)
        await repo.set_status(listing, "closed", owner.id)
        assert listing.published_at is not None
        trail = [(e.from_status, e.to_status) for e in await repo.history(listing.id)]
        assert trail == [(None, "draft"), ("draft", "active"), ("active", "closed")]
        assert [x.id for x in await repo.list_by_owner(owner.id)] == [listing.id]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("kind", "'stolen'"),
        ("category", "'furniture'"),
        ("status", "'archived'"),
        ("title", "'x'"),
        ("description", "'short'"),
        ("occurred_from", "now() + interval '1 day'"),
    ],
)
def test_database_rejects_invalid_listings(database_url, column, value):
    values = {
        "kind": "'lost'",
        "title": "'Keys'",
        "description": "'A ring of three keys with a red tag.'",
        "category": "'keys'",
        "area": "'Gym'",
        "occurred_from": "now() - interval '1 day'",
        "occurred_to": "now()",
        "status": "'draft'",
        column: value,
    }
    with psycopg.connect(database_url) as conn:
        owner = conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash)"
            " VALUES (gen_random_uuid(), 'o@example.com', 'O', 'h') RETURNING id"
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                f"INSERT INTO listings (id, owner_id, {', '.join(values)})"
                f" VALUES (gen_random_uuid(), %s, {', '.join(values.values())})",
                (owner,),
            )


@pytest.mark.anyio
async def test_deleting_a_user_deletes_their_listings(make_session, database_url):
    async with make_session() as db:
        owner = await SqlUserRepository(db).create("leaver@example.com", "Leaver", "hash")
        listing = await SqlListingRepository(db).create(owner.id, FIELDS)
    with psycopg.connect(database_url) as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (owner.id,))
        assert conn.execute("SELECT count(*) FROM listings").fetchone()[0] == 0
        assert (
            conn.execute(
                "SELECT count(*) FROM listing_events WHERE listing_id = %s", (listing.id,)
            ).fetchone()[0]
            == 0
        )


@pytest.fixture
def client(make_session, redis_url):
    async def db():
        async with make_session() as session:
            yield session

    async def redis():
        client = Redis.from_url(redis_url)
        try:
            yield client
        finally:
            await client.aclose()

    main.app.dependency_overrides[get_db] = db
    main.app.dependency_overrides[get_redis] = redis
    main.app.dependency_overrides[get_settings] = lambda: Settings(cookie_secure=False)
    store = InMemoryStore()
    main.app.dependency_overrides[get_store] = lambda: store
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_create_publish_edit_withdraw(client):
    r = client.post(
        "/auth/register",
        json={
            "email": "owner@example.com",
            "password": "correct horse battery",
            "display_name": "Owner",
        },
    )
    csrf = {"X-CSRF-Token": r.json()["csrf_token"]}
    body = {**FIELDS, "occurred_from": FIELDS["occurred_from"].isoformat(),
            "occurred_to": FIELDS["occurred_to"].isoformat()}
    listing = client.post("/listings", json=body, headers=csrf).json()
    path = f"/listings/{listing['id']}"

    assert TestClient(main.app).get(path).status_code == 404
    assert client.post(f"{path}/publish", headers=csrf).status_code == 409  # no photo yet
    files = {"file": ("p.jpg", image_bytes(), "image/jpeg")}
    photo = client.post(f"{path}/photos", files=files, headers=csrf).json()
    assert client.post(f"{path}/publish", headers=csrf).json()["status"] == "active"
    assert TestClient(main.app).get(photo["thumb_url"]).status_code == 200
    assert TestClient(main.app).get(path).status_code == 200
    r = client.patch(path, json={"title": "Black folding umbrella"}, headers=csrf)
    assert r.json()["title"] == "Black folding umbrella"
    assert client.post(f"{path}/withdraw", headers=csrf).json()["status"] == "closed"
    assert client.patch(path, json={"title": "Again"}, headers=csrf).status_code == 409
    assert TestClient(main.app).get(path).status_code == 404
    assert TestClient(main.app).get(photo["url"]).status_code == 404
