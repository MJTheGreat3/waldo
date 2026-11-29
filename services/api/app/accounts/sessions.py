"""Server-side sessions in Redis.

The browser holds a random token in an HttpOnly cookie. Redis stores only the
token's SHA-256, so a copy of Redis cannot be replayed as a cookie. Each
session also carries a CSRF token that state-changing requests must echo.

A set per user lists the keys of that user's sessions, so a password change or
an account deletion can end all of them. A key in the set whose session has
expired is harmless; it is dropped the next time the set is cleared.
"""

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis


@dataclass(frozen=True)
class Session:
    user_id: uuid.UUID
    csrf_token: str


def _key(token: str) -> str:
    return "session:" + hashlib.sha256(token.encode()).hexdigest()


def _user_key(user_id: uuid.UUID) -> str:
    return f"user-sessions:{user_id}"


class SessionStore:
    def __init__(self, redis: Redis, ttl_seconds: int):
        self.redis = redis
        self.ttl = ttl_seconds

    async def create(self, user_id: uuid.UUID) -> tuple[str, Session]:
        token = secrets.token_urlsafe(32)
        session = Session(user_id=user_id, csrf_token=secrets.token_urlsafe(32))
        value = json.dumps({"user_id": str(user_id), "csrf": session.csrf_token})
        await self.redis.set(_key(token), value, ex=self.ttl)
        await self.redis.sadd(_user_key(user_id), _key(token))
        # The set lives as long as the newest session could.
        await self.redis.expire(_user_key(user_id), self.ttl)
        return token, session

    async def get(self, token: str) -> Session | None:
        """Look up a session and extend it, so active users stay signed in."""
        key = _key(token)
        raw = await self.redis.get(key)
        if raw is None:
            return None
        await self.redis.expire(key, self.ttl)
        data = json.loads(raw)
        user_id = uuid.UUID(data["user_id"])
        await self.redis.expire(_user_key(user_id), self.ttl)
        return Session(user_id=user_id, csrf_token=data["csrf"])

    async def delete(self, token: str) -> None:
        key = _key(token)
        raw = await self.redis.get(key)
        await self.redis.delete(key)
        if raw is not None:
            await self.redis.srem(_user_key(uuid.UUID(json.loads(raw)["user_id"])), key)

    async def delete_all(self, user_id: uuid.UUID, keep: str | None = None) -> int:
        """End every session of a user, except the one for `keep` if given.
        Returns how many sessions were ended."""
        index = _user_key(user_id)
        kept = _key(keep) if keep else None
        keys = {k.decode() if isinstance(k, bytes) else k for k in await self.redis.smembers(index)}
        doomed = [k for k in keys if k != kept]
        ended = await self.redis.delete(*doomed) if doomed else 0
        if doomed:
            await self.redis.srem(index, *doomed)
        return ended
