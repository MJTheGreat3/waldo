"""FastAPI dependencies for sessions, the current user and CSRF checks."""

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.repository import SqlUserRepository, UserRepository
from app.accounts.sessions import Session, SessionStore
from app.db import get_db
from app.models import User
from app.settings import Settings, get_settings

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


def get_repo(db: Annotated[AsyncSession, Depends(get_db)]) -> UserRepository:
    return SqlUserRepository(db)


def get_sessions(
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionStore:
    return SessionStore(redis, settings.session_ttl_seconds)


def client_id(request: Request) -> str:
    """The caller's address for rate limits.

    nginx appends the address it saw to X-Forwarded-For, so the last entry is
    the one a client cannot forge. Without nginx (tests, direct calls) use the
    socket address.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


async def current_session(
    request: Request,
    sessions: Annotated[SessionStore, Depends(get_sessions)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Session:
    token = request.cookies.get(settings.session_cookie)
    session = await sessions.get(token) if token else None
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    # Every state-changing request from a signed-in browser must echo the token.
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent, session.csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token")
    return session


async def current_user(
    session: Annotated[Session, Depends(current_session)],
    repo: Annotated[UserRepository, Depends(get_repo)],
) -> User:
    user = await repo.get_by_id(session.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    # Suspending ends the sessions too; this catches one created in the same moment.
    if user.status == "suspended":
        raise HTTPException(status.HTTP_403_FORBIDDEN, SUSPENDED)
    return user


# Moderators review reports and claims (FR-023). Admins manage settings, not content.
MODERATOR_ROLES = frozenset({"moderator"})
SUSPENDED = "This account is suspended"


async def current_admin(user: Annotated[User, Depends(current_user)]) -> User:
    """The caller, if they are an admin (FR-026). Others get 404."""
    if user.role != "admin":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return user


async def current_moderator(user: Annotated[User, Depends(current_user)]) -> User:
    """The caller, if they are a moderator. Others get 404, as if the page were not there."""
    if user.role not in MODERATOR_ROLES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return user


async def optional_session(
    request: Request,
    sessions: Annotated[SessionStore, Depends(get_sessions)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Session | None:
    """The session if there is one, for pages that anyone may read."""
    token = request.cookies.get(settings.session_cookie)
    return await sessions.get(token) if token else None
