"""
Infrastructure Adapter: Redis Token Blacklist
Implements ITokenBlacklist using aioredis.
Token revocation must survive service restarts — Redis persistence handles this.
"""
import redis.asyncio as aioredis
from app.application.ports.token_blacklist import ITokenBlacklist


class RedisTokenBlacklist(ITokenBlacklist):
    def __init__(self, redis_client: aioredis.Redis) -> None:
        self._redis = redis_client
        self._prefix = "blacklist:"

    async def blacklist(self, token: str, ttl_seconds: int) -> None:
        key = f"{self._prefix}{token}"
        await self._redis.setex(key, ttl_seconds, "1")

    async def is_blacklisted(self, token: str) -> bool:
        key = f"{self._prefix}{token}"
        return await self._redis.exists(key) > 0
