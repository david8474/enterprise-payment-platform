"""
Application Use Cases: AuthService
Clean Architecture - Application Layer
Orchestrates domain objects; depends on repository interfaces (not implementations).
Has zero knowledge of HTTP, databases, or frameworks.
"""
from __future__ import annotations
import logging
from datetime import datetime, timedelta
from uuid import UUID

from app.domain.entities.user import User, UserRole, UserStatus
from app.domain.exceptions import (
    UserNotFoundError,
    UserAlreadyExistsError,
    InvalidCredentialsError,
    AccountLockedError,
    AccountSuspendedError,
    TokenExpiredError,
    TokenInvalidError,
)
from app.domain.repositories.user_repository import IUserRepository
from app.domain.value_objects.token import Token, TokenType
from app.application.ports.password_hasher import IPasswordHasher
from app.application.ports.token_service import ITokenService
from app.application.ports.token_blacklist import ITokenBlacklist

logger = logging.getLogger(__name__)


class AuthApplicationService:
    """
    Application Service — coordinates domain objects and ports.
    Each method is a single use case (SOLID: Single Responsibility).
    """

    def __init__(
        self,
        user_repository: IUserRepository,
        password_hasher: IPasswordHasher,
        token_service: ITokenService,
        token_blacklist: ITokenBlacklist,
    ) -> None:
        # Dependency Injection — all dependencies are abstractions
        self._users = user_repository
        self._hasher = password_hasher
        self._tokens = token_service
        self._blacklist = token_blacklist

    # ------------------------------------------------------------------ #
    #  Use Case: Register                                                  #
    # ------------------------------------------------------------------ #
    async def register(
        self,
        email: str,
        password: str,
        role: UserRole = UserRole.CUSTOMER,
    ) -> User:
        existing = await self._users.find_by_email(email)
        if existing:
            raise UserAlreadyExistsError(email)

        hashed = await self._hasher.hash(password)
        user = User(email=email, hashed_password=hashed, role=role)
        saved = await self._users.save(user)
        logger.info("user_registered", extra={"user_id": str(saved.id)})
        return saved

    # ------------------------------------------------------------------ #
    #  Use Case: Login                                                     #
    # ------------------------------------------------------------------ #
    async def login(self, email: str, password: str) -> dict:
        user = await self._users.find_by_email(email)
        if not user:
            raise InvalidCredentialsError()

        if user.is_locked():
            raise AccountLockedError()

        if user.status == UserStatus.SUSPENDED:
            raise AccountSuspendedError()

        if not await self._hasher.verify(password, user.hashed_password):
            user.record_failed_login()
            await self._users.update(user)
            raise InvalidCredentialsError()

        user.reset_login_attempts()
        user.activate()
        await self._users.update(user)

        access_token = await self._tokens.create_access_token(user)
        refresh_token = await self._tokens.create_refresh_token(user)

        logger.info("user_login", extra={"user_id": str(user.id)})
        return {
            "access_token": access_token.value,
            "refresh_token": refresh_token.value,
            "token_type": "bearer",
            "expires_at": access_token.expires_at.isoformat(),
        }

    # ------------------------------------------------------------------ #
    #  Use Case: Refresh Token                                            #
    # ------------------------------------------------------------------ #
    async def refresh_token(self, refresh_token_str: str) -> dict:
        if await self._blacklist.is_blacklisted(refresh_token_str):
            raise TokenInvalidError()

        token = await self._tokens.verify_token(refresh_token_str, TokenType.REFRESH)
        if token.is_expired():
            raise TokenExpiredError()

        user = await self._users.find_by_id(UUID(token.subject))
        if not user:
            raise UserNotFoundError(token.subject)

        # Rotate: blacklist old refresh token (prevents replay)
        await self._blacklist.blacklist(refresh_token_str, ttl_seconds=86400 * 7)

        new_access = await self._tokens.create_access_token(user)
        new_refresh = await self._tokens.create_refresh_token(user)

        return {
            "access_token": new_access.value,
            "refresh_token": new_refresh.value,
            "token_type": "bearer",
            "expires_at": new_access.expires_at.isoformat(),
        }

    # ------------------------------------------------------------------ #
    #  Use Case: Logout                                                    #
    # ------------------------------------------------------------------ #
    async def logout(self, access_token_str: str) -> None:
        await self._blacklist.blacklist(access_token_str, ttl_seconds=3600)
        logger.info("user_logout")

    # ------------------------------------------------------------------ #
    #  Use Case: Introspect (used by API Gateway / other services)        #
    # ------------------------------------------------------------------ #
    async def introspect(self, access_token_str: str) -> dict:
        if await self._blacklist.is_blacklisted(access_token_str):
            raise TokenInvalidError()

        token = await self._tokens.verify_token(access_token_str, TokenType.ACCESS)
        if token.is_expired():
            raise TokenExpiredError()

        user = await self._users.find_by_id(UUID(token.subject))
        if not user or not user.is_active():
            raise TokenInvalidError()

        return {
            "sub": str(user.id),
            "email": user.email,
            "role": user.role.value,
            "active": True,
        }
