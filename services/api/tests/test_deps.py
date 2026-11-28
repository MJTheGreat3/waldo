import psycopg
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app import deps


def test_only_configured_dependencies_are_checked(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert deps.dependency_checks() == {}

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db/waldo")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    assert set(deps.dependency_checks()) == {"postgres", "redis"}


@pytest.mark.anyio
async def test_unreachable_postgres_raises(monkeypatch):
    # Port 1 on localhost: refused immediately, so the check fails fast.
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/waldo")
    with pytest.raises(psycopg.OperationalError):
        await deps.check_postgres()


@pytest.mark.anyio
async def test_unreachable_redis_raises(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    with pytest.raises(RedisConnectionError):
        await deps.check_redis()


@pytest.fixture
def anyio_backend():
    return "asyncio"
