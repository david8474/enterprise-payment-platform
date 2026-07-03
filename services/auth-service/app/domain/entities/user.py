"""
Domain Entity: User
Clean Architecture - Domain Layer (innermost, no external dependencies)
Embodies business rules and invariants for the Auth bounded context.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4


class UserRole(str, Enum):
    ADMIN = "admin"
    MERCHANT = "merchant"
    CUSTOMER = "customer"
    SERVICE = "service"  # machine-to-machine


class UserStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    PENDING_VERIFICATION = "pending_verification"


@dataclass
class User:
    """
    Aggregate root for the Auth bounded context.
    Business invariants are enforced here, not in the DB layer.
    """
    id: UUID = field(default_factory=uuid4)
    email: str = ""
    hashed_password: str = ""
    role: UserRole = UserRole.CUSTOMER
    status: UserStatus = UserStatus.PENDING_VERIFICATION
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    failed_login_attempts: int = 0
    locked_until: datetime | None = None

    # --- Business Rules (Domain Logic lives here, not in services) ---

    def is_active(self) -> bool:
        return self.status == UserStatus.ACTIVE

    def is_locked(self) -> bool:
        if self.locked_until is None:
            return False
        return datetime.utcnow() < self.locked_until

    def record_failed_login(self, lockout_threshold: int = 5) -> None:
        """Domain rule: lock after N failed attempts."""
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= lockout_threshold:
            from datetime import timedelta
            self.locked_until = datetime.utcnow() + timedelta(minutes=15)

    def reset_login_attempts(self) -> None:
        self.failed_login_attempts = 0
        self.locked_until = None

    def activate(self) -> None:
        self.status = UserStatus.ACTIVE
        self.updated_at = datetime.utcnow()
