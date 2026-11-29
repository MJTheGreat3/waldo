"""Server-side sessions in Redis.

The browser holds a random token in an HttpOnly cookie. Redis stores only the
token's SHA-256, so a copy of Redis cannot be replayed as a cookie. Each
session also carries a CSRF token that state-changing requests must echo.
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


class SessionStore:
    def __init__(self, redis: Redis, ttl_seconds: int):
        self.redis = redis
        self.ttl = ttl_seconds

    async def create(self, user_id: uuid.UUID) -> tuple[str, Session]:
        token = secrets.token_urlsafe(32)
        session = Session(user_id=user_id, csrf_token=secrets.token_urlsafe(32))
        value = json.dumps({"user_id": str(user_id), "csrf": session.csrf_token})
        await self.redis.set(_key(token), value, ex=self.ttl)
        return token, session

    async def get(self, token: str) -> Session | None:
        """Look up a session and extend it, so active users stay signed in."""
        key = _key(token)
        raw = await self.redis.get(key)
        if raw is None:
            return None
        await self.redis.expire(key, self.ttl)
        data = json.loads(raw)
        return Session(user_id=uuid.UUID(data["user_id"]), csrf_token=data["csrf"])

    async def delete(self, token: str) -> None:
        await self.redis.delete(_key(token))
