"""Runtime settings for the api, read from the environment once."""

import os
from dataclasses import dataclass
from functools import lru_cache


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    session_cookie: str = "waldo_session"
    session_ttl_seconds: int = 7 * 24 * 3600
    # Secure cookies need HTTPS. The kind cluster and compose serve plain HTTP
    # on localhost, so their deployments set COOKIE_SECURE=false.
    cookie_secure: bool = True
    # Login: per email (guessing one account) and per client (spraying many).
    login_per_email: int = 5
    login_per_client: int = 20
    login_window_seconds: int = 15 * 60
    register_per_client: int = 10
    register_window_seconds: int = 3600
    # Photos (SRS 4.1: JPEG, PNG or WebP, at most 5 per listing, 5 MB each).
    max_photos_per_listing: int = 5
    max_photo_bytes: int = 5 * 1024 * 1024
    photo_uploads_per_hour: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings(
        session_ttl_seconds=int(os.getenv("SESSION_TTL_SECONDS", Settings.session_ttl_seconds)),
        cookie_secure=_bool("COOKIE_SECURE", True),
    )
