"""Accounts against the real schema, Postgres and Redis."""

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app import main
from app.accounts.deps import get_redis
from app.accounts.repository import EmailTaken, SqlUserRepository
from app.db import get_db
from app.settings import Settings, get_settings

pytestmark = pytest.mark.integration


@pytest.mark.anyio
async def test_repository_round_trip(make_session):
    async with make_session() as db:
        repo = SqlUserRepository(db)
        user = await repo.create("Bob@Example.com", "Bob", "hash")
        assert user.email == "bob@example.com"
        assert user.role == "user"
        assert user.created_at is not None
        assert (await repo.get_by_email("BOB@example.com")).id == user.id
        assert (await repo.get_by_id(user.id)).display_name == "Bob"


@pytest.mark.anyio
async def test_duplicate_email_is_rejected_by_the_database(make_session):
    async with make_session() as db:
        await SqlUserRepository(db).create("carol@example.com", "Carol", "hash")
    async with make_session() as db:
        with pytest.raises(EmailTaken):
            await SqlUserRepository(db).create("CAROL@example.com", "Carol 2", "hash")


def test_schema_constraints(database_url):
    with psycopg.connect(database_url) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, role)"
                " VALUES (gen_random_uuid(), 'x@example.com', 'X', 'h', 'superuser')"
            )
        conn.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash)"
                " VALUES (gen_random_uuid(), 'Mixed@Example.com', 'X', 'h')"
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
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_register_login_logout(client, database_url):
    body = {
        "email": "Dana@Example.com",
        "password": "correct horse battery",
        "display_name": "Dana",
    }
    r = client.post("/auth/register", json=body)
    assert r.status_code == 201, r.text
    assert client.post("/auth/register", json=body).status_code == 409

    fresh = TestClient(main.app)
    r = fresh.post("/auth/login", json={"email": "dana@example.com", "password": body["password"]})
    assert r.status_code == 200
    csrf = r.json()["csrf_token"]
    assert fresh.get("/auth/me").json()["user"]["display_name"] == "Dana"

    with psycopg.connect(database_url) as conn:
        hash_, last_login = conn.execute(
            "SELECT password_hash, last_login_at FROM users WHERE email = 'dana@example.com'"
        ).fetchone()
    assert hash_.startswith("$argon2id$")
    assert last_login is not None

    assert fresh.post("/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert fresh.get("/auth/me").status_code == 401
