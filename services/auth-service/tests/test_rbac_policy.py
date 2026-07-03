"""
Unit Tests: RBAC Policy
Pure domain logic — no async, no I/O. Covers every role/permission combination.
"""
import pytest

from app.domain.entities.user import UserRole
from app.domain.policies.rbac import RBACPolicy, Permission, PermissionDeniedError


class TestRBACPolicy:
    # ── Admin has all permissions ─────────────────────────────────────
    def test_admin_has_all_permissions(self):
        for perm in Permission:
            assert RBACPolicy.has_permission(UserRole.ADMIN, perm)

    # ── Merchant permissions ──────────────────────────────────────────
    def test_merchant_can_create_payment(self):
        assert RBACPolicy.has_permission(UserRole.MERCHANT, Permission.PAYMENT_CREATE)

    def test_merchant_can_read_own_payments(self):
        assert RBACPolicy.has_permission(UserRole.MERCHANT, Permission.PAYMENT_READ_OWN)

    def test_merchant_can_refund(self):
        assert RBACPolicy.has_permission(UserRole.MERCHANT, Permission.PAYMENT_REFUND)

    def test_merchant_cannot_read_all_payments(self):
        assert not RBACPolicy.has_permission(UserRole.MERCHANT, Permission.PAYMENT_READ_ALL)

    def test_merchant_cannot_suspend_users(self):
        assert not RBACPolicy.has_permission(UserRole.MERCHANT, Permission.USER_SUSPEND)

    # ── Customer permissions ──────────────────────────────────────────
    def test_customer_can_create_payment(self):
        assert RBACPolicy.has_permission(UserRole.CUSTOMER, Permission.PAYMENT_CREATE)

    def test_customer_can_read_own_payments(self):
        assert RBACPolicy.has_permission(UserRole.CUSTOMER, Permission.PAYMENT_READ_OWN)

    def test_customer_cannot_refund(self):
        assert not RBACPolicy.has_permission(UserRole.CUSTOMER, Permission.PAYMENT_REFUND)

    def test_customer_cannot_read_all_users(self):
        assert not RBACPolicy.has_permission(UserRole.CUSTOMER, Permission.USER_READ_ALL)

    # ── Service permissions ───────────────────────────────────────────
    def test_service_can_read_all_payments(self):
        assert RBACPolicy.has_permission(UserRole.SERVICE, Permission.PAYMENT_READ_ALL)

    def test_service_cannot_create_payment(self):
        assert not RBACPolicy.has_permission(UserRole.SERVICE, Permission.PAYMENT_CREATE)

    # ── require_permission ────────────────────────────────────────────
    def test_require_permission_passes_when_allowed(self):
        # Should not raise
        RBACPolicy.require_permission(UserRole.MERCHANT, Permission.PAYMENT_CREATE)

    def test_require_permission_raises_when_denied(self):
        with pytest.raises(PermissionDeniedError) as exc_info:
            RBACPolicy.require_permission(UserRole.CUSTOMER, Permission.PAYMENT_REFUND)
        assert "customer" in str(exc_info.value)
        assert "payment:refund" in str(exc_info.value)

    def test_permission_denied_error_carries_role_and_permission(self):
        try:
            RBACPolicy.require_permission(UserRole.CUSTOMER, Permission.USER_SUSPEND)
        except PermissionDeniedError as e:
            assert e.role == UserRole.CUSTOMER
            assert e.permission == Permission.USER_SUSPEND
