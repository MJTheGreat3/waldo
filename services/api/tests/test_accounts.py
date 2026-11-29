"""Accounts flows against in-memory users and fakeredis."""

import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient

from app import main
from app.accounts import passwords
from app.accounts.deps import get_redis, get_repo
from app.settings import Settings, get_settings
from tests.fakes import InMemoryUsers

ALICE = {"email": "Alice@Example.com", "password": "correct horse battery", "display_name": "Alice"}


@pytest.fixture
def users():
    return InMemoryUsers()


@pytest.fixture
def redis():
    return FakeAsyncRedis()


@pytest.fixture
def client(users, redis):
    main.app.dependency_overrides[get_repo] = lambda: users
    main.app.dependency_overrides[get_redis] = lambda: redis
    main.app.dependency_overrides[get_settings] = lambda: Settings(cookie_secure=False)
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def register(client, **overrides):
    return client.post("/auth/register", json={**ALICE, **overrides})


def login(client, email=ALICE["email"], password=ALICE["password"], **kwargs):
    return client.post("/auth/login", json={"email": email, "password": password}, **kwargs)


# Registration


def test_register_creates_account_and_signs_in(client, users):
    r = register(client)
    assert r.status_code == 201
    body = r.json()
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["role"] == "user"
    assert body["csrf_token"]
    cookie = r.headers["set-cookie"]
    assert "waldo_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    # The password is stored only as an argon2id hash.
    (user,) = users.users.values()
    assert user.password_hash.startswith("$argon2id$")
    assert client.get("/auth/me").json()["user"]["email"] == "alice@example.com"


def test_register_rejects_duplicate_email_in_any_case(client):
    assert register(client).status_code == 201
    r = register(TestClient(main.app), email="ALICE@example.COM")
    assert r.status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"password": "short"},
        {"password": "x" * 129},
        {"display_name": "   "},
        {"display_name": "x" * 61},
    ],
)
def test_register_validates_input(client, overrides):
    assert register(client, **overrides).status_code == 422


def test_register_requires_json(client):
    # A cross-site HTML form can only send form encoding, never JSON.
    r = client.post("/auth/register", data=ALICE)
    assert r.status_code == 422


# Login


def test_login_with_correct_password(client):
    register(client)
    fresh = TestClient(main.app)
    r = login(fresh, email="ALICE@example.com")
    assert r.status_code == 200
    assert r.json()["user"]["display_name"] == "Alice"
    assert fresh.get("/auth/me").status_code == 200


def test_login_failures_look_the_same(client):
    register(client)
    wrong_password = login(TestClient(main.app), password="wrong password!")
    unknown_email = login(TestClient(main.app), email="nobody@example.com")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Invalid email or password"}


def test_login_issues_a_new_session_token(client):
    first = register(client).cookies["waldo_session"]
    second = login(client).cookies["waldo_session"]
    assert first != second
    # The old token no longer works.
    stale = TestClient(main.app, cookies={"waldo_session": first})
    assert stale.get("/auth/me").status_code == 401


def test_login_upgrades_an_outdated_hash(client, users, monkeypatch):
    register(client)
    (user,) = users.users.values()
    monkeypatch.setattr(passwords, "needs_rehash", lambda h: True)
    monkeypatch.setattr("app.accounts.routes.needs_rehash", lambda h: True)
    before = user.password_hash
    assert login(TestClient(main.app)).status_code == 200
    assert user.password_hash != before
    assert passwords.verify_password(user.password_hash, ALICE["password"])


def test_login_is_rate_limited_per_email(client):
    register(client)
    limit = Settings().login_per_email
    for _ in range(limit):
        assert login(TestClient(main.app), password="wrong password!").status_code == 401
    r = login(TestClient(main.app))
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 0


def test_login_is_rate_limited_per_client(client):
    limit = Settings().login_per_client
    for i in range(limit):
        assert login(client, email=f"user{i}@example.com").status_code == 401
    assert login(client, email="another@example.com").status_code == 429


def test_rate_limit_uses_the_address_nginx_appended(client):
    limit = Settings().login_per_client
    # Clients can prepend anything; only the last hop (added by nginx) counts.
    for i in range(limit):
        headers = {"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.7"}
        login(client, email=f"u{i}@example.com", headers=headers)
    r = login(client, email="x@example.com", headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.7"})
    assert r.status_code == 429
    other = login(client, email="x@example.com", headers={"X-Forwarded-For": "198.51.100.9"})
    assert other.status_code == 401


# Session and CSRF


def test_me_without_session(client):
    assert client.get("/auth/me").status_code == 401


def test_logout_needs_the_csrf_token(client):
    csrf = register(client).json()["csrf_token"]
    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    r = client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_logout_without_session(client):
    assert client.post("/auth/logout", headers={"X-CSRF-Token": "x"}).status_code == 401


def test_me_returns_the_session_csrf_token(client):
    csrf = register(client).json()["csrf_token"]
    assert client.get("/auth/me").json()["csrf_token"] == csrf


@pytest.mark.anyio
async def test_sessions_are_stored_hashed(client, redis):
    token = register(client).cookies["waldo_session"]
    keys = [k.decode() for k in await redis.keys("session:*")]
    assert len(keys) == 1
    assert token not in keys[0]


def test_secure_cookie_by_default(users, redis):
    main.app.dependency_overrides[get_repo] = lambda: users
    main.app.dependency_overrides[get_redis] = lambda: redis
    main.app.dependency_overrides[get_settings] = lambda: Settings()
    try:
        r = register(TestClient(main.app))
        assert "Secure" in r.headers["set-cookie"]
    finally:
        main.app.dependency_overrides.clear()
