"""Accounts endpoints, mounted at /auth (/api/auth through nginx)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.asyncio import Redis

from app.accounts import ratelimit
from app.accounts.deps import (
    client_id,
    current_session,
    current_user,
    get_redis,
    get_repo,
    get_sessions,
)
from app.accounts.passwords import hash_password, needs_rehash, verify_password
from app.accounts.repository import EmailTaken, UserRepository
from app.accounts.schemas import LoginIn, RegisterIn, SessionOut, UserOut
from app.accounts.sessions import Session, SessionStore
from app.models import User
from app.settings import Settings, get_settings

log = logging.getLogger("waldo.accounts")
router = APIRouter(prefix="/auth", tags=["accounts"])

INVALID_LOGIN = "Invalid email or password"

Repo = Annotated[UserRepository, Depends(get_repo)]
Sessions = Annotated[SessionStore, Depends(get_sessions)]
Config = Annotated[Settings, Depends(get_settings)]
RedisClient = Annotated[Redis, Depends(get_redis)]


async def _limit(redis: Redis, key: str, limit: int, window: int) -> None:
    allowed, retry_after = await ratelimit.allow(redis, key, limit, window)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts, try again later",
            headers={"Retry-After": str(retry_after)},
        )


async def _start_session(
    request: Request, response: Response, user: User, sessions: SessionStore, settings: Settings
) -> SessionOut:
    # A fresh token on every sign-in, so a token planted before login is useless.
    old = request.cookies.get(settings.session_cookie)
    if old:
        await sessions.delete(old)
    token, session = await sessions.create(user.id)
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return SessionOut(
        user=UserOut.model_validate(user, from_attributes=True), csrf_token=session.csrf_token
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    repo: Repo,
    sessions: Sessions,
    settings: Config,
    redis: RedisClient,
) -> SessionOut:
    await _limit(
        redis,
        f"register:{client_id(request)}",
        settings.register_per_client,
        settings.register_window_seconds,
    )
    try:
        user = await repo.create(body.email, body.display_name, hash_password(body.password))
    except EmailTaken:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An account with this email already exists"
        ) from None
    log.info("account created", extra={"user_id": str(user.id)})
    return await _start_session(request, response, user, sessions, settings)


@router.post("/login")
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    repo: Repo,
    sessions: Sessions,
    settings: Config,
    redis: RedisClient,
) -> SessionOut:
    email = body.email.lower()
    window = settings.login_window_seconds
    await _limit(redis, f"login:client:{client_id(request)}", settings.login_per_client, window)
    await _limit(redis, f"login:email:{email}", settings.login_per_email, window)

    user = await repo.get_by_email(email)
    if not verify_password(user.password_hash if user else None, body.password):
        log.info("login failed", extra={"reason": "bad_credentials"})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)
    assert user is not None
    new_hash = hash_password(body.password) if needs_rehash(user.password_hash) else None
    await repo.record_login(user, new_hash)
    log.info("login", extra={"user_id": str(user.id)})
    return await _start_session(request, response, user, sessions, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(current_session)],
    sessions: Sessions,
    settings: Config,
) -> None:
    token = request.cookies.get(settings.session_cookie)
    if token:
        await sessions.delete(token)
    response.delete_cookie(
        settings.session_cookie,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    log.info("logout", extra={"user_id": str(session.user_id)})


@router.get("/me")
async def me(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(current_session)],
) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(user, from_attributes=True), csrf_token=session.csrf_token
    )
