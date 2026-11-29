"""Fixtures for tests against a real Postgres and Redis (`make test-integration`).

Each run creates a fresh `waldo_test` database next to the one in DATABASE_URL,
migrates it to head, and uses Redis database 15, so dev data is untouched.
"""

import os
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from redis import Redis
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import sqlalchemy_url

ALEMBIC_INI = os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
TEST_DB = "waldo_test"


def _with_db(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


@pytest.fixture(scope="session")
def database_url():
    base = os.environ.get("DATABASE_URL")
    if not base:
        pytest.skip("DATABASE_URL is not set")
    admin = _with_db(base, "postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    url = _with_db(base, TEST_DB)
    previous = os.environ["DATABASE_URL"]
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(ALEMBIC_INI), "head")
    os.environ["DATABASE_URL"] = previous
    return url


@pytest.fixture
def redis_url():
    base = os.environ.get("REDIS_URL")
    if not base:
        pytest.skip("REDIS_URL is not set")
    url = _with_db(base, "15")
    Redis.from_url(url).flushdb()
    return url


@pytest.fixture
def make_session(database_url):
    """A factory for sessions on the test database. NullPool, because the test
    client runs each request on its own event loop."""
    engine = create_async_engine(sqlalchemy_url(database_url), poolclass=NullPool)

    def factory() -> AsyncSession:
        return AsyncSession(engine, expire_on_commit=False)

    return factory


@pytest.fixture(autouse=True)
def clean_tables(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("TRUNCATE users CASCADE")
