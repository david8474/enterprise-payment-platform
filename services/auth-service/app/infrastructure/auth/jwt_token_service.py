"""
Infrastructure Adapter: Extended JWT Token Service
Adds create_client_token for OAuth2 machine-to-machine flows.
"""
from __future__ import annotations
from datetime import datetime, timedelta
from typing import List

from jose import jwt, JWTError

from app.domain.entities.user import User
from app.domain.entities.oauth2_client import OAuth2Client
from app.domain.exceptions import TokenInvalidError
from app.domain.value_objects.token import Token, TokenType
from app.application.ports.token_service import ITokenService
from app.core.config import Settings


class JWTTokenService(ITokenService):
    """
    JWT token adapter supporting both user tokens and OAuth2 client tokens.
    Tokens carry type claims so the verifier can reject wrong token types.
    """

    def __init__(self, settings: Settings) -> None:
        self._secret = settings.jwt_secret_key
        self._algorithm = settings.jwt_algorithm
        self._access_ttl = settings.jwt_access_token_expire_minutes
        self._refresh_ttl = settings.jwt_refresh_token_expire_days

    async def create_access_token(self, user: User) -> Token:
        return await self._create_token(
            subject=str(user.id),
            extra_claims={"email": user.email, "role": user.role.value, "type": TokenType.ACCESS.value},
            ttl=timedelta(minutes=self._access_ttl),
            token_type=TokenType.ACCESS,
        )

    async def create_refresh_token(self, user: User) -> Token:
        return await self._create_token(
            subject=str(user.id),
            extra_claims={"type": TokenType.REFRESH.value},
            ttl=timedelta(days=self._refresh_ttl),
            token_type=TokenType.REFRESH,
        )

    async def create_client_token(self, client: OAuth2Client, scopes: List[str]) -> Token:
        """
        OAuth2 client_credentials access token.
        Uses sub=client_id instead of user ID so it's distinguishable downstream.
        """
        return await self._create_token(
            subject=client.client_id,
            extra_claims={
                "type": TokenType.ACCESS.value,
                "grant": "client_credentials",
                "scope": " ".join(scopes),
                "client_name": client.name,
            },
            ttl=timedelta(hours=1),
            token_type=TokenType.ACCESS,
        )

    async def verify_token(self, token_str: str, token_type: TokenType) -> Token:
        try:
            payload = jwt.decode(token_str, self._secret, algorithms=[self._algorithm])
        except JWTError:
            raise TokenInvalidError()

        if payload.get("type") != token_type.value:
            raise TokenInvalidError()

        exp = datetime.utcfromtimestamp(payload["exp"])
        return Token(
            value=token_str,
            token_type=token_type,
            expires_at=exp,
            subject=payload["sub"],
        )

    async def _create_token(
        self,
        subject: str,
        extra_claims: dict,
        ttl: timedelta,
        token_type: TokenType,
    ) -> Token:
        expires_at = datetime.utcnow() + ttl
        payload = {
            "sub": subject,
            "exp": expires_at,
            "iat": datetime.utcnow(),
            **extra_claims,
        }
        encoded = jwt.encode(payload, self._secret, algorithm=self._algorithm)
        return Token(value=encoded, token_type=token_type, expires_at=expires_at, subject=subject)
