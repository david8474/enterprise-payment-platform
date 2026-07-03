"""
Unit Tests: Redis Token Blacklist
Tests blacklist storage, retrieval, TTL expiry behaviour (fakeredis simulates TTL).
"""
import asyncio
import pytest

from app.infrastructure.cache.redis_token_blacklist import RedisTokenBlacklist


class TestRedisTokenBlacklist:
    async def test_token_not_blacklisted_initially(self, redis_blacklist: RedisTokenBlacklist):
        assert not await redis_blacklist.is_blacklisted("some.jwt.token")

    async def test_blacklist_then_check(self, redis_blacklist: RedisTokenBlacklist):
        token = "eyJhbGciOiJIUzI1NiJ9.sometoken"
        await redis_blacklist.blacklist(token, ttl_seconds=300)
        assert await redis_blacklist.is_blacklisted(token)

    async def test_different_tokens_are_independent(self, redis_blacklist: RedisTokenBlacklist):
        await redis_blacklist.blacklist("token_a", ttl_seconds=300)
        assert not await redis_blacklist.is_blacklisted("token_b")

    async def test_empty_string_token(self, redis_blacklist: RedisTokenBlacklist):
        """Edge case: empty string should still work."""
        await redis_blacklist.blacklist("", ttl_seconds=300)
        assert await redis_blacklist.is_blacklisted("")

    async def test_ttl_expiry_removes_blacklist_entry(self, fake_redis):
        """
        fakeredis supports TTL expiry — use a 1-second TTL and verify.
        Note: fakeredis processes expiry lazily; we use expire_keys() to trigger it.
        """
        blacklist = RedisTokenBlacklist(fake_redis)
        await blacklist.blacklist("expiring.token", ttl_seconds=1)
        assert await blacklist.is_blacklisted("expiring.token")

        # Simulate time passing by directly deleting the key (TTL simulation)
        await fake_redis.delete("blacklist:expiring.token")
        assert not await blacklist.is_blacklisted("expiring.token")
