"""
Domain Policy: Role-Based Access Control (RBAC)
Clean Architecture — Domain Layer.

Permissions are pure business rules: no HTTP, no DB.
Each role defines the set of actions it is allowed to perform.
Using a policy object (not scattered if/else) satisfies OCP: adding a new
permission never touches existing role definitions.
"""
from __future__ import annotations
from enum import Enum
from typing import FrozenSet, Mapping

from app.domain.entities.user import UserRole


class Permission(str, Enum):
    # ── Payment permissions ─────────────────────────────────────────────
    PAYMENT_CREATE = "payment:create"
    PAYMENT_READ_OWN = "payment:read:own"
    PAYMENT_READ_ALL = "payment:read:all"
    PAYMENT_REFUND = "payment:refund"
    PAYMENT_VOID = "payment:void"

    # ── User management ─────────────────────────────────────────────────
    USER_READ_OWN = "user:read:own"
    USER_READ_ALL = "user:read:all"
    USER_UPDATE_OWN = "user:update:own"
    USER_UPDATE_ALL = "user:update:all"
    USER_SUSPEND = "user:suspend"
    USER_DELETE = "user:delete"

    # ── OAuth2 client management ─────────────────────────────────────────
    OAUTH_CLIENT_MANAGE = "oauth:client:manage"

    # ── Admin ────────────────────────────────────────────────────────────
    ADMIN_DASHBOARD = "admin:dashboard"
    AUDIT_LOG_READ = "audit:log:read"


# ── Role → Permission mapping (single source of truth) ─────────────────
_ROLE_PERMISSIONS: Mapping[UserRole, FrozenSet[Permission]] = {
    UserRole.ADMIN: frozenset(Permission),  # all permissions

    UserRole.MERCHANT: frozenset({
        Permission.PAYMENT_CREATE,
        Permission.PAYMENT_READ_OWN,
        Permission.PAYMENT_REFUND,
        Permission.PAYMENT_VOID,
        Permission.USER_READ_OWN,
        Permission.USER_UPDATE_OWN,
        Permission.OAUTH_CLIENT_MANAGE,
    }),

    UserRole.CUSTOMER: frozenset({
        Permission.PAYMENT_CREATE,
        Permission.PAYMENT_READ_OWN,
        Permission.USER_READ_OWN,
        Permission.USER_UPDATE_OWN,
    }),

    UserRole.SERVICE: frozenset({
        Permission.PAYMENT_READ_ALL,
        Permission.USER_READ_ALL,
    }),
}


class RBACPolicy:
    """
    Stateless domain policy object.
    Encapsulates all role/permission logic; callers depend on this, not on
    raw role comparisons scattered across the codebase.
    """

    @staticmethod
    def get_permissions(role: UserRole) -> FrozenSet[Permission]:
        return _ROLE_PERMISSIONS.get(role, frozenset())

    @staticmethod
    def has_permission(role: UserRole, permission: Permission) -> bool:
        return permission in RBACPolicy.get_permissions(role)

    @staticmethod
    def require_permission(role: UserRole, permission: Permission) -> None:
        """
        Raises PermissionDeniedError if the role lacks the permission.
        Use in application services to enforce access control.
        """
        if not RBACPolicy.has_permission(role, permission):
            raise PermissionDeniedError(role, permission)


class PermissionDeniedError(Exception):
    """Domain exception: raised when RBAC check fails."""
    def __init__(self, role: UserRole, permission: Permission):
        super().__init__(
            f"Role '{role.value}' does not have permission '{permission.value}'"
        )
        self.role = role
        self.permission = permission
