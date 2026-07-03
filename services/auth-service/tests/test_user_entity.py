"""
Unit Tests: User Domain Entity
Pure domain tests — no async, no I/O, no frameworks.
"""
import pytest
from datetime import datetime, timedelta

from app.domain.entities.user import User, UserRole, UserStatus


class TestUserEntity:
    def test_active_user_is_active(self):
        user = User(status=UserStatus.ACTIVE)
        assert user.is_active()

    def test_pending_user_is_not_active(self):
        user = User(status=UserStatus.PENDING_VERIFICATION)
        assert not user.is_active()

    def test_not_locked_by_default(self):
        user = User()
        assert not user.is_locked()

    def test_locked_until_in_future_is_locked(self):
        user = User(locked_until=datetime.utcnow() + timedelta(minutes=10))
        assert user.is_locked()

    def test_locked_until_in_past_is_not_locked(self):
        user = User(locked_until=datetime.utcnow() - timedelta(minutes=1))
        assert not user.is_locked()

    def test_record_failed_login_increments_counter(self):
        user = User()
        user.record_failed_login()
        assert user.failed_login_attempts == 1

    def test_lock_triggered_at_threshold(self):
        user = User()
        for _ in range(5):
            user.record_failed_login(lockout_threshold=5)
        assert user.is_locked()
        assert user.locked_until is not None

    def test_lock_not_triggered_below_threshold(self):
        user = User()
        for _ in range(4):
            user.record_failed_login(lockout_threshold=5)
        assert not user.is_locked()

    def test_reset_login_attempts_clears_counter_and_lock(self):
        user = User()
        for _ in range(5):
            user.record_failed_login()
        assert user.is_locked()

        user.reset_login_attempts()
        assert user.failed_login_attempts == 0
        assert user.locked_until is None
        assert not user.is_locked()

    def test_activate_sets_active_status(self):
        user = User(status=UserStatus.PENDING_VERIFICATION)
        user.activate()
        assert user.status == UserStatus.ACTIVE

    def test_activate_updates_updated_at(self):
        before = datetime.utcnow()
        user = User(status=UserStatus.PENDING_VERIFICATION)
        user.activate()
        assert user.updated_at >= before
