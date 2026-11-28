"""Readiness checks for the API's dependencies, enabled by their URL env vars."""

import os

import psycopg
from redis.asyncio import Redis

TIMEOUT_SECONDS = 2


async def check_postgres() -> bool:
    url = os.environ["DATABASE_URL"]
    async with await psycopg.AsyncConnection.connect(url, connect_timeout=TIMEOUT_SECONDS) as conn:
        await conn.execute("SELECT 1")
    return True


async def check_redis() -> bool:
    client = Redis.from_url(
        os.environ["REDIS_URL"],
        socket_connect_timeout=TIMEOUT_SECONDS,
        socket_timeout=TIMEOUT_SECONDS,
    )
    try:
        return bool(await client.ping())
    finally:
        await client.aclose()


def dependency_checks() -> dict:
    """Only check what is configured, so the API still runs on its own in tests."""
    checks = {}
    if os.getenv("DATABASE_URL"):
        checks["postgres"] = check_postgres
    if os.getenv("REDIS_URL"):
        checks["redis"] = check_redis
    return checks
