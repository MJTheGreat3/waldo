"""Fixed-window rate limits on Redis counters."""

from redis.asyncio import Redis


async def allow(redis: Redis, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Count one attempt. Returns (allowed, seconds until the window resets)."""
    full_key = f"ratelimit:{key}"
    count = await redis.incr(full_key)
    if count == 1:
        await redis.expire(full_key, window_seconds)
    ttl = await redis.ttl(full_key)
    return count <= limit, max(ttl, 1)
