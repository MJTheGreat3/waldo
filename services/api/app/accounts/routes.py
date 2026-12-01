"""Accounts endpoints, mounted at /auth (/api/auth through nginx)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.asyncio import Redis

from app.accounts import ratelimit
from app.accounts.deps import (
    SUSPENDED,
    client_id,
    current_session,
    current_user,
    get_redis,
    get_repo,
    get_sessions,
)
from app.accounts.passwords import hash_password, needs_rehash, verify_password
from app.accounts.repository import EmailTaken, UserRepository
from app.accounts.schemas import (
    DeleteAccountIn,
    LoginIn,
    PasswordIn,
    ProfileIn,
    RegisterIn,
    SessionOut,
    UserOut,
)
from app.accounts.sessions import Session, SessionStore
from app.claims.repository import Claims
from app.models import User
from app.photos.deps import Photos
from app.photos.storage import PhotoStore, StorageError, full_key, get_store, thumb_key
from app.settings import Settings, get_settings

log = logging.getLogger("waldo.accounts")
router = APIRouter(prefix="/auth", tags=["accounts"])

INVALID_LOGIN = "Invalid email or password"
WRONG_PASSWORD = "Your password is not correct"

Repo = Annotated[UserRepository, Depends(get_repo)]
Sessions = Annotated[SessionStore, Depends(get_sessions)]
Config = Annotated[Settings, Depends(get_settings)]
RedisClient = Annotated[Redis, Depends(get_redis)]
CurrentUser = Annotated[User, Depends(current_user)]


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
    # Only after the password matched, so this tells nothing to someone guessing.
    if user.status == "suspended":
        log.info("login refused", extra={"user_id": str(user.id), "reason": "suspended"})
        raise HTTPException(status.HTTP_403_FORBIDDEN, SUSPENDED)
    new_hash = hash_password(body.password) if needs_rehash(user.password_hash) else None
    await repo.record_login(user, new_hash)
    log.info("login", extra={"user_id": str(user.id)})
    return await _start_session(request, response, user, sessions, settings)


def _clear_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.session_cookie,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


async def _recheck_password(user: User, password: str, redis: Redis, settings: Settings) -> None:
    """Ask for the password again before a sensitive change. Rate-limited per
    account, so a stolen session can't be used to guess it."""
    await _limit(
        redis, f"reauth:{user.id}", settings.login_per_email, settings.login_window_seconds
    )
    if not verify_password(user.password_hash, password):
        log.info("password recheck failed", extra={"user_id": str(user.id)})
        raise HTTPException(status.HTTP_403_FORBIDDEN, WRONG_PASSWORD)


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
    _clear_cookie(response, settings)
    log.info("logout", extra={"user_id": str(session.user_id)})


@router.get("/me")
async def me(
    user: Annotated[User, Depends(current_user)],
    session: Annotated[Session, Depends(current_session)],
) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(user, from_attributes=True), csrf_token=session.csrf_token
    )


@router.patch("/me")
async def update_profile(
    body: ProfileIn,
    user: CurrentUser,
    session: Annotated[Session, Depends(current_session)],
    repo: Repo,
) -> SessionOut:
    user = await repo.update(user, display_name=body.display_name)
    log.info("profile updated", extra={"user_id": str(user.id)})
    return SessionOut(
        user=UserOut.model_validate(user, from_attributes=True), csrf_token=session.csrf_token
    )


@router.post("/password")
async def change_password(
    body: PasswordIn,
    request: Request,
    response: Response,
    user: CurrentUser,
    repo: Repo,
    sessions: Sessions,
    settings: Config,
    redis: RedisClient,
) -> SessionOut:
    """Change the password, sign out every other session and start a new one here."""
    await _recheck_password(user, body.current_password, redis, settings)
    if body.new_password == body.current_password:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The new password must be different from the current one",
        )
    user = await repo.update(user, password_hash=hash_password(body.new_password))
    ended = await sessions.delete_all(user.id)
    log.info("password changed", extra={"user_id": str(user.id), "sessions_ended": ended})
    return await _start_session(request, response, user, sessions, settings)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    body: DeleteAccountIn,
    response: Response,
    user: CurrentUser,
    repo: Repo,
    photos: Photos,
    store: Annotated[PhotoStore, Depends(get_store)],
    sessions: Sessions,
    settings: Config,
    redis: RedisClient,
    claims: Claims,
) -> None:
    """Delete the account, its listings and their photos, and end every session.

    The rows go first, in one transaction. Then the photo files: if storage
    fails, the files are left without any row pointing at them, so nobody can
    reach them through the api. The log line names how many were left.
    """
    await _recheck_password(user, body.password, redis, settings)
    user_id = user.id
    photo_ids = await photos.ids_owned_by(user_id)
    # The account's claims go with it; a listing one of them held is open again.
    await claims.release_for_claimant(user_id)
    await repo.delete(user)
    keys = [key for pid in photo_ids for key in (full_key(pid), thumb_key(pid))]
    left_behind = 0
    for start in range(0, len(keys), 1000):  # S3 deletes up to 1000 keys at once
        batch = keys[start : start + 1000]
        try:
            await store.delete(batch)
        except StorageError:
            left_behind += len(batch)
    ended = await sessions.delete_all(user_id)
    _clear_cookie(response, settings)
    extra = {"user_id": str(user_id), "photos": len(photo_ids), "sessions_ended": ended}
    if left_behind:
        log.warning("account deleted, photo files left in storage",
                    extra={**extra, "objects_left": left_behind})
    else:
        log.info("account deleted", extra=extra)
