"""
Unit Tests: Auth Application Service
Tests all use cases: register, login, refresh, logout, introspect.
All infrastructure dependencies are mocked — no DB or Redis required.
"""
import pytest
from datetime import datetime, timedelta
from uuid import uuid4

from app.application.services.auth_service import AuthApplicationService
from app.domain.entities.user import User, UserRole, UserStatus
from app.domain.exceptions import (
    UserAlreadyExistsError,
    InvalidCredentialsError,
    AccountLockedError,
    AccountSuspendedError,
    TokenInvalidError,
    TokenExpiredError,
)
from tests.conftest import make_valid_token, TEST_JWT_SECRET


class TestRegister:
    async def test_register_new_user_returns_user(self, auth_service, user_repo):
        user = await auth_service.register("new@example.com", "StrongP@ssword1!")
        assert user.email == "new@example.com"
        assert user.role == UserRole.CUSTOMER

    async def test_register_hashes_password(self, auth_service, user_repo, password_hasher):
        await auth_service.register("hash@example.com", "StrongP@ssword1!")
        saved = await user_repo.find_by_email("hash@example.com")
        assert saved.hashed_password != "StrongP@ssword1!"
        assert await password_hasher.verify("StrongP@ssword1!", saved.hashed_password)

    async def test_register_duplicate_email_raises(self, auth_service):
        await auth_service.register("dup@example.com", "StrongP@ssword1!")
        with pytest.raises(UserAlreadyExistsError):
            await auth_service.register("dup@example.com", "OtherP@ssword2!")

    async def test_register_with_custom_role(self, auth_service):
        user = await auth_service.register("merchant@example.com", "StrongP@ssword1!", UserRole.MERCHANT)
        assert user.role == UserRole.MERCHANT


class TestLogin:
    async def test_login_returns_tokens(self, auth_service):
        await auth_service.register("login@example.com", "StrongP@ssword1!")
        result = await auth_service.login("login@example.com", "StrongP@ssword1!")
        assert "access_token" in result
        assert "refresh_token" in result
        assert result["token_type"] == "bearer"
        assert "expires_at" in result

    async def test_login_wrong_password_raises(self, auth_service):
        await auth_service.register("wrongpw@example.com", "StrongP@ssword1!")
        with pytest.raises(InvalidCredentialsError):
            await auth_service.login("wrongpw@example.com", "WrongPassword!")

    async def test_login_unknown_email_raises(self, auth_service):
        with pytest.raises(InvalidCredentialsError):
            await auth_service.login("ghost@example.com", "AnyPassword1!")

    async def test_login_increments_failed_attempts_on_wrong_password(self, auth_service, user_repo):
        await auth_service.register("attempt@example.com", "Correct1!")
        for _ in range(3):
            try:
                await auth_service.login("attempt@example.com", "WrongPassword!")
            except InvalidCredentialsError:
                pass
        user = await user_repo.find_by_email("attempt@example.com")
        assert user.failed_login_attempts == 3

    async def test_login_locks_account_after_5_failures(self, auth_service, user_repo):
        await auth_service.register("lockme@example.com", "Correct1!")
        for _ in range(5):
            try:
                await auth_service.login("lockme@example.com", "WrongPassword!")
            except (InvalidCredentialsError, AccountLockedError):
                pass

        user = await user_repo.find_by_email("lockme@example.com")
        assert user.is_locked()

    async def test_login_locked_account_raises(self, auth_service, user_repo):
        await auth_service.register("locked@example.com", "Correct1!")
        user = await user_repo.find_by_email("locked@example.com")
        # Force lock
        for _ in range(5):
            user.record_failed_login()
        await user_repo.update(user)

        with pytest.raises(AccountLockedError):
            await auth_service.login("locked@example.com", "Correct1!")

    async def test_login_suspended_account_raises(self, auth_service, user_repo):
        await auth_service.register("suspended@example.com", "Correct1!")
        user = await user_repo.find_by_email("suspended@example.com")
        user.status = UserStatus.SUSPENDED
        await user_repo.update(user)

        with pytest.raises(AccountSuspendedError):
            await auth_service.login("suspended@example.com", "Correct1!")

    async def test_successful_login_resets_failed_attempts(self, auth_service, user_repo):
        await auth_service.register("reset@example.com", "Correct1!")
        user = await user_repo.find_by_email("reset@example.com")
        user.failed_login_attempts = 3
        await user_repo.update(user)

        await auth_service.login("reset@example.com", "Correct1!")

        updated = await user_repo.find_by_email("reset@example.com")
        assert updated.failed_login_attempts == 0


class TestRefreshToken:
    async def test_refresh_returns_new_tokens(self, auth_service):
        await auth_service.register("refresh@example.com", "Correct1!")
        tokens = await auth_service.login("refresh@example.com", "Correct1!")

        new_tokens = await auth_service.refresh_token(tokens["refresh_token"])
        assert "access_token" in new_tokens
        assert "refresh_token" in new_tokens
        # Rotated: new refresh token must differ from old
        assert new_tokens["refresh_token"] != tokens["refresh_token"]

    async def test_refresh_blacklists_old_token(self, auth_service, redis_blacklist):
        await auth_service.register("blacklist@example.com", "Correct1!")
        tokens = await auth_service.login("blacklist@example.com", "Correct1!")
        old_refresh = tokens["refresh_token"]

        await auth_service.refresh_token(old_refresh)

        assert await redis_blacklist.is_blacklisted(old_refresh)

    async def test_refresh_rejects_blacklisted_token(self, auth_service, redis_blacklist):
        await auth_service.register("replay@example.com", "Correct1!")
        tokens = await auth_service.login("replay@example.com", "Correct1!")
        old_refresh = tokens["refresh_token"]

        await auth_service.refresh_token(old_refresh)

        with pytest.raises(TokenInvalidError):
            await auth_service.refresh_token(old_refresh)


class TestLogout:
    async def test_logout_blacklists_access_token(self, auth_service, redis_blacklist, user_repo):
        await auth_service.register("logout@example.com", "Correct1!")
        tokens = await auth_service.login("logout@example.com", "Correct1!")
        access = tokens["access_token"]

        await auth_service.logout(access)
        assert await redis_blacklist.is_blacklisted(access)


class TestIntrospect:
    async def test_introspect_valid_token(self, auth_service):
        await auth_service.register("introspect@example.com", "Correct1!")
        tokens = await auth_service.login("introspect@example.com", "Correct1!")

        info = await auth_service.introspect(tokens["access_token"])
        assert info["email"] == "introspect@example.com"
        assert info["active"] is True

    async def test_introspect_blacklisted_token_raises(self, auth_service, redis_blacklist):
        await auth_service.register("blk2@example.com", "Correct1!")
        tokens = await auth_service.login("blk2@example.com", "Correct1!")
        access = tokens["access_token"]
        await auth_service.logout(access)

        with pytest.raises(TokenInvalidError):
            await auth_service.introspect(access)
