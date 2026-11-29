"""Database URL handling shared by the API and the migrations."""

import os


def sqlalchemy_url(url: str | None = None) -> str:
    """Point SQLAlchemy at psycopg 3 for the plain postgresql:// URL the services share."""
    url = url or os.environ["DATABASE_URL"]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url
