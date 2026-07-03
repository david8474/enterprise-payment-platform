"""
Unit Tests: JWT Token Service
Covers token creation, verification, expiry, and type validation.
"""
import pytest
from datetime import datetime, timedelta

from jose import jwt as _jwt

from app.domain.entities.user import User, UserRole, UserStatus
from app.domain.entities.oauth2_client import OAuth2Client, OAuth2ClientStatus
from app.domain.exceptions import TokenInvalidError
from app.domain.value_objects.token import TokenType
from app.infrastructure.auth.jwt_token_service import JWTTokenService
from tests.conftest import TEST_JWT_SECRET


class TestJWTTokenService:
    async def test_create_access_token_returns_token(self, jwt_service, active_user):
        token = await jwt_service.create_access_token(active_user)
        assert token.token_type == TokenType.ACCESS
        assert token.subject == str(active_user.id)
        assert not token.is_expired()

    async def test_create_refresh_token_has_longer_ttl(self, jwt_service, active_user):
        access = await jwt_service.create_access_token(active_user)
        refresh = await jwt_service.create_refresh_token(active_user)
        assert refresh.expires_at > access.expires_at

    async def test_verify_access_token_succeeds(self, jwt_service, active_user):
        token = await jwt_service.create_access_token(active_user)
        verified = await jwt_service.verify_token(token.value, TokenType.ACCESS)
        assert verified.subject == str(active_user.id)

    async def test_verify_wrong_type_raises(self, jwt_service, active_user):
        access_token = await jwt_service.create_access_token(active_user)
        with pytest.raises(TokenInvalidError):
            # Try to verify access token as refresh token
            await jwt_service.verify_token(access_token.value, TokenType.REFRESH)

    async def test_verify_tampered_token_raises(self, jwt_service, active_user):
        token = await jwt_service.create_access_token(active_user)
        tampered = token.value[:-5] + "XXXXX"
        with pytest.raises(TokenInvalidError):
            await jwt_service.verify_token(tampered, TokenType.ACCESS)

    async def test_access_token_contains_role_claim(self, jwt_service, active_user):
        token = await jwt_service.create_access_token(active_user)
        payload = _jwt.decode(token.value, TEST_JWT_SECRET, algorithms=["HS256"])
        assert payload["role"] == active_user.role.value

    async def test_access_token_contains_email_claim(self, jwt_service, active_user):
        token = await jwt_service.create_access_token(active_user)
        payload = _jwt.decode(token.value, TEST_JWT_SECRET, algorithms=["HS256"])
        assert payload["email"] == active_user.email

    async def test_create_client_token(self, jwt_service, oauth2_client):
        token = await jwt_service.create_client_token(
            oauth2_client,
            scopes=["payment:create"],
        )
        assert token.token_type == TokenType.ACCESS
        payload = _jwt.decode(token.value, TEST_JWT_SECRET, algorithms=["HS256"])
        assert payload["sub"] == oauth2_client.client_id
        assert payload["grant"] == "client_credentials"
        assert "payment:create" in payload["scope"]
