"""
FastAPI Dependency Injection Container (complete rewrite)
Composition Root — wires all layers together.
Uses app.state for shared resources (engine, redis, httpx) created once at startup.
"""
from __future__ import annotations
from typing import AsyncGenerator
from uuid import UUID

import httpx
import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.services.auth_service import AuthApplicationService
from app.application.services.oauth2_service import OAuth2ApplicationService
from app.application.services.payment_gateway_service import PaymentGatewayApplicationService
from app.core.config import get_settings, Settings
from app.domain.exceptions import TokenInvalidError, TokenExpiredError
from app.domain.value_objects.token import TokenType
from app.infrastructure.auth.bcrypt_password_hasher import BcryptPasswordHasher
from app.infrastructure.auth.jwt_token_service import JWTTokenService
from app.infrastructure.cache.redis_token_blacklist import RedisTokenBlacklist
from app.infrastructure.database.user_repository import PostgresUserRepository
from app.infrastructure.database.oauth2_client_repository import PostgresOAuth2ClientRepository
from app.infrastructure.gateway.http_payment_gateway import HttpPaymentGateway

bearer_scheme = HTTPBearer(auto_error=False)


# ── Shared settings (singleton) ──────────────────────────────────────

def get_settings_dep() -> Settings:
    return get_settings()


# ── Per-request DB session (from pooled engine on app.state) ─────────

async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """
    Yields a transactional AsyncSession from the shared engine pool.
    The engine is initialised once in app lifespan (main.py) and stored on app.state.
    """
    factory: async_sessionmaker = request.app.state.session_factory
    async with factory() as session:
        async with session.begin():
            yield session


# ── Redis client (from app.state) ────────────────────────────────────

def get_redis(request: Request) -> aioredis.Redis:
    return request.app.state.redis


# ── httpx client (from app.state) ────────────────────────────────────

def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


# ── Service factories ─────────────────────────────────────────────────

async def get_auth_service(
    session: AsyncSession = Depends(get_db_session),
    redis: aioredis.Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings_dep),
) -> AuthApplicationService:
    return AuthApplicationService(
        user_repository=PostgresUserRepository(session),
        password_hasher=BcryptPasswordHasher(rounds=12),
        token_service=JWTTokenService(settings),
        token_blacklist=RedisTokenBlacklist(redis),
    )


async def get_oauth2_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> OAuth2ApplicationService:
    return OAuth2ApplicationService(
        client_repo=PostgresOAuth2ClientRepository(session),
        hasher=BcryptPasswordHasher(rounds=12),
        token_service=JWTTokenService(settings),
    )


async def get_payment_gateway_service(
    settings: Settings = Depends(get_settings_dep),
    http_client: httpx.AsyncClient = Depends(get_http_client),
) -> PaymentGatewayApplicationService:
    gateway = HttpPaymentGateway(
        base_url=settings.payment_service_url,
        internal_token=settings.internal_service_token,
        client=http_client,
    )
    return PaymentGatewayApplicationService(gateway=gateway)


# ── Authentication helpers ────────────────────────────────────────────

async def get_current_user_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings_dep),
    redis: aioredis.Redis = Depends(get_redis),
) -> dict:
    """
    Validates the Bearer token and returns its decoded claims dict.
    Used by protected endpoints that need the full payload (role, email, etc.).
    """
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_str = credentials.credentials
    blacklist = RedisTokenBlacklist(redis)
    if await blacklist.is_blacklisted(token_str):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked")

    svc = JWTTokenService(settings)
    try:
        token = await svc.verify_token(token_str, TokenType.ACCESS)
    except (TokenInvalidError, TokenExpiredError) as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Decode payload for callers
    from jose import jwt as _jwt
    payload = _jwt.decode(token_str, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    return payload


async def get_current_user_id(
    claims: dict = Depends(get_current_user_claims),
) -> UUID:
    return UUID(claims["sub"])
