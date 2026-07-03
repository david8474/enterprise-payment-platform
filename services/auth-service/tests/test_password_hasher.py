"""
Unit Tests: Bcrypt Password Hasher
"""
import pytest

from app.infrastructure.auth.bcrypt_password_hasher import BcryptPasswordHasher


class TestBcryptPasswordHasher:
    """Uses rounds=4 (injected via fixture) for fast tests."""

    async def test_hash_is_not_plaintext(self, password_hasher):
        hashed = await password_hasher.hash("MySecret1!")
        assert hashed != "MySecret1!"

    async def test_hash_starts_with_bcrypt_prefix(self, password_hasher):
        hashed = await password_hasher.hash("MySecret1!")
        assert hashed.startswith("$2b$")

    async def test_verify_correct_password_returns_true(self, password_hasher):
        hashed = await password_hasher.hash("Correct1!")
        assert await password_hasher.verify("Correct1!", hashed)

    async def test_verify_wrong_password_returns_false(self, password_hasher):
        hashed = await password_hasher.hash("Correct1!")
        assert not await password_hasher.verify("Wrong1!", hashed)

    async def test_two_hashes_of_same_password_differ(self, password_hasher):
        """bcrypt uses a random salt — same input never produces same output."""
        h1 = await password_hasher.hash("Same1!")
        h2 = await password_hasher.hash("Same1!")
        assert h1 != h2

    async def test_verify_both_hashes_succeed(self, password_hasher):
        h1 = await password_hasher.hash("Same1!")
        h2 = await password_hasher.hash("Same1!")
        assert await password_hasher.verify("Same1!", h1)
        assert await password_hasher.verify("Same1!", h2)
