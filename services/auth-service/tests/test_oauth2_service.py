"""
Unit Tests: OAuth2 Application Service
Tests client registration, client_credentials grant, revocation.
"""
import pytest

from app.application.services.oauth2_service import OAuth2ApplicationService
from app.domain.entities.oauth2_client import OAuth2ClientStatus
from app.domain.exceptions import (
    OAuthInvalidClientError,
    OAuthScopeError,
    OAuthClientNotFoundError,
)


class TestOAuth2ClientRegistration:
    async def test_register_returns_client_id_and_secret(self, oauth2_service, active_user):
        result = await oauth2_service.register_client(
            name="My App",
            allowed_scopes=["payment:create"],
            owner_id=active_user.id,
        )
        assert "client_id" in result
        assert "client_secret" in result
        assert result["name"] == "My App"
        assert result["allowed_scopes"] == ["payment:create"]

    async def test_register_hashes_secret(self, oauth2_service, client_repo, active_user, password_hasher):
        result = await oauth2_service.register_client(
            name="Secure App",
            allowed_scopes=["payment:create"],
            owner_id=active_user.id,
        )
        stored = await client_repo.find_by_client_id(result["client_id"])
        assert stored.hashed_secret != result["client_secret"]
        assert await password_hasher.verify(result["client_secret"], stored.hashed_secret)

    async def test_client_id_is_unique(self, oauth2_service, active_user):
        r1 = await oauth2_service.register_client("App1", ["payment:create"], active_user.id)
        r2 = await oauth2_service.register_client("App2", ["payment:create"], active_user.id)
        assert r1["client_id"] != r2["client_id"]


class TestClientCredentialsGrant:
    async def _register_and_get(self, oauth2_service, active_user):
        result = await oauth2_service.register_client(
            name="Grant Test",
            allowed_scopes=["payment:create", "payment:read:own"],
            owner_id=active_user.id,
        )
        return result["client_id"], result["client_secret"]

    async def test_grant_returns_access_token(self, oauth2_service, active_user):
        cid, secret = await self._register_and_get(oauth2_service, active_user)
        result = await oauth2_service.client_credentials_grant(
            cid, secret, ["payment:create"]
        )
        assert "access_token" in result
        assert result["token_type"] == "bearer"
        assert result["expires_in"] == 3600

    async def test_grant_with_full_scope(self, oauth2_service, active_user):
        cid, secret = await self._register_and_get(oauth2_service, active_user)
        result = await oauth2_service.client_credentials_grant(cid, secret, [])
        # Empty scope → defaults to all allowed scopes
        assert "access_token" in result

    async def test_grant_wrong_secret_raises(self, oauth2_service, active_user):
        cid, _ = await self._register_and_get(oauth2_service, active_user)
        with pytest.raises(OAuthInvalidClientError):
            await oauth2_service.client_credentials_grant(cid, "wrong-secret", [])

    async def test_grant_unknown_client_raises(self, oauth2_service):
        with pytest.raises(OAuthInvalidClientError):
            await oauth2_service.client_credentials_grant("nonexistent", "secret", [])

    async def test_grant_disallowed_scope_raises(self, oauth2_service, active_user):
        cid, secret = await self._register_and_get(oauth2_service, active_user)
        with pytest.raises(OAuthScopeError):
            await oauth2_service.client_credentials_grant(
                cid, secret, ["admin:dashboard"]  # not in allowed_scopes
            )


class TestClientRevocation:
    async def test_revoke_owned_client(self, oauth2_service, client_repo, active_user):
        result = await oauth2_service.register_client(
            "Revoke Me", ["payment:create"], active_user.id
        )
        await oauth2_service.revoke_client(result["client_id"], active_user.id)

        stored = await client_repo.find_by_client_id(result["client_id"])
        assert stored.status == OAuth2ClientStatus.REVOKED

    async def test_revoke_revoked_client_rejects_grant(self, oauth2_service, active_user):
        result = await oauth2_service.register_client("App", ["payment:create"], active_user.id)
        cid, secret = result["client_id"], result["client_secret"]

        await oauth2_service.revoke_client(cid, active_user.id)

        with pytest.raises(OAuthInvalidClientError):
            await oauth2_service.client_credentials_grant(cid, secret, [])

    async def test_revoke_other_owners_client_raises(self, oauth2_service, active_user):
        from uuid import uuid4
        other_owner = uuid4()
        result = await oauth2_service.register_client("App", ["payment:create"], active_user.id)
        with pytest.raises(OAuthInvalidClientError):
            await oauth2_service.revoke_client(result["client_id"], other_owner)
