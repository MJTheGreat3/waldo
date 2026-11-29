"""Database access shared by the API and the migrations."""

import os
from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine


def sqlalchemy_url(url: str | None = None) -> str:
    """Point SQLAlchemy at psycopg 3 for the plain postgresql:// URL the services share."""
    url = url or os.environ["DATABASE_URL"]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(sqlalchemy_url(), pool_size=5, pool_pre_ping=True)


async def get_db() -> AsyncIterator[AsyncSession]:
    """One session per request; callers commit what they change."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as session:
        yield session
