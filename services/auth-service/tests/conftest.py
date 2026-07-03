"""
Shared pytest fixtures for the auth-service test suite.
Uses fakeredis (in-process Redis), AsyncMock repositories, and a real
JWTTokenService with a test secret — no external services required.
"""
from __future__ import annotations
import asyncio
from datetime import datetime, timedelta
from typing import Optional, List
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4, UUID

import pytest
import fakeredis.aioredis
from jose import jwt as _jwt

from app.application.ports.password_hasher import IPasswordHasher
from app.application.ports.token_blacklist import ITokenBlacklist
from app.application.ports.token_service import ITokenService
from app.application.services.auth_service import AuthApplicationService
from app.application.services.oauth2_service import OAuth2ApplicationService
from app.application.services.payment_gateway_service import PaymentGatewayApplicationService
from app.core.config import Settings
from app.domain.entities.user import User, UserRole, UserStatus
from app.domain.entities.oauth2_client import OAuth2Client, OAuth2ClientStatus
from app.domain.repositories.user_repository import IUserRepository
from app.domain.repositories.oauth2_client_repository import IOAuth2ClientRepository
from app.domain.value_objects.token import Token, TokenType
from app.infrastructure.auth.bcrypt_password_hasher import BcryptPasswordHasher
from app.infrastructure.auth.jwt_token_service import JWTTokenService
from app.infrastructure.cache.redis_token_blacklist import RedisTokenBlacklist


# ── Test Settings ─────────────────────────────────────────────────────

TEST_JWT_SECRET = "test-secret-key-exactly-32-chars!!"

@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        redis_url="redis://localhost:6379/0",
        jwt_secret_key=TEST_JWT_SECRET,
        payment_service_url="http://payment-service-test:8080",
        internal_service_token="test-internal-token",
    )


# ── Fake Redis ────────────────────────────────────────────────────────

@pytest.fixture
async def fake_redis():
    client = await fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def redis_blacklist(fake_redis) -> RedisTokenBlacklist:
    return RedisTokenBlacklist(fake_redis)


# ── Domain object factories ───────────────────────────────────────────

@pytest.fixture
def active_user() -> User:
    return User(
        id=uuid4(),
        email="alice@example.com",
        hashed_password="$2b$12$fakehash",
        role=UserRole.MERCHANT,
        status=UserStatus.ACTIVE,
    )


@pytest.fixture
def pending_user() -> User:
    return User(
        id=uuid4(),
        email="bob@example.com",
        hashed_password="$2b$12$fakehash",
        role=UserRole.CUSTOMER,
        status=UserStatus.PENDING_VERIFICATION,
    )


@pytest.fixture
def oauth2_client(active_user: User) -> OAuth2Client:
    return OAuth2Client(
        id=uuid4(),
        client_id="client_testid123",
        hashed_secret="$2b$12$fakehash",
        name="Test Client",
        allowed_scopes=["payment:create", "payment:read:own"],
        owner_id=active_user.id,
        status=OAuth2ClientStatus.ACTIVE,
    )


# ── Infrastructure adapters under test ───────────────────────────────

@pytest.fixture
def jwt_service(settings: Settings) -> JWTTokenService:
    return JWTTokenService(settings)


@pytest.fixture
def password_hasher() -> BcryptPasswordHasher:
    # Use rounds=4 in tests — much faster than production rounds=12
    return BcryptPasswordHasher(rounds=4)


# ── Mock repositories ─────────────────────────────────────────────────

class MockUserRepository(IUserRepository):
    def __init__(self):
        self._store: dict[str, User] = {}

    async def find_by_id(self, user_id: UUID) -> Optional[User]:
        return next((u for u in self._store.values() if u.id == user_id), None)

    async def find_by_email(self, email: str) -> Optional[User]:
        return self._store.get(email)

    async def save(self, user: User) -> User:
        self._store[user.email] = user
        return user

    async def update(self, user: User) -> User:
        self._store[user.email] = user
        return user

    async def delete(self, user_id: UUID) -> None:
        self._store = {k: v for k, v in self._store.items() if v.id != user_id}


class MockOAuth2ClientRepository(IOAuth2ClientRepository):
    def __init__(self):
        self._store: dict[str, OAuth2Client] = {}

    async def find_by_client_id(self, client_id: str) -> Optional[OAuth2Client]:
        return self._store.get(client_id)

    async def find_by_owner(self, owner_id: UUID) -> List[OAuth2Client]:
        return [c for c in self._store.values() if c.owner_id == owner_id]

    async def save(self, client: OAuth2Client) -> OAuth2Client:
        self._store[client.client_id] = client
        return client

    async def update(self, client: OAuth2Client) -> OAuth2Client:
        self._store[client.client_id] = client
        return client


@pytest.fixture
def user_repo() -> MockUserRepository:
    return MockUserRepository()


@pytest.fixture
def client_repo() -> MockOAuth2ClientRepository:
    return MockOAuth2ClientRepository()


# ── Service fixtures ──────────────────────────────────────────────────

@pytest.fixture
def auth_service(
    user_repo: MockUserRepository,
    password_hasher: BcryptPasswordHasher,
    jwt_service: JWTTokenService,
    redis_blacklist: RedisTokenBlacklist,
) -> AuthApplicationService:
    return AuthApplicationService(
        user_repository=user_repo,
        password_hasher=password_hasher,
        token_service=jwt_service,
        token_blacklist=redis_blacklist,
    )


@pytest.fixture
def oauth2_service(
    client_repo: MockOAuth2ClientRepository,
    password_hasher: BcryptPasswordHasher,
    jwt_service: JWTTokenService,
) -> OAuth2ApplicationService:
    return OAuth2ApplicationService(
        client_repo=client_repo,
        hasher=password_hasher,
        token_service=jwt_service,
    )


# ── Valid JWT factory helper ──────────────────────────────────────────

def make_valid_token(user: User, secret: str, ttl_minutes: int = 30) -> str:
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role.value,
        "type": "access",
        "exp": datetime.utcnow() + timedelta(minutes=ttl_minutes),
        "iat": datetime.utcnow(),
    }
    return _jwt.encode(payload, secret, algorithm="HS256")
