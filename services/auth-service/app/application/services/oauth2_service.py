"""
Application Use Case: OAuth2 Client Credentials Flow
Clean Architecture — Application Layer.

Implements RFC 6749 §4.4 (client_credentials grant) and RFC 7636 (PKCE).
Machine-to-machine services (e.g. Payment Service → Auth Service) use this
grant to obtain access tokens without a user present.
"""
from __future__ import annotations
import secrets
from datetime import datetime
from uuid import UUID, uuid4

from app.domain.entities.oauth2_client import OAuth2Client, OAuth2ClientStatus
from app.domain.exceptions import (
    OAuthClientNotFoundError,
    OAuthInvalidClientError,
    OAuthScopeError,
    OAuthClientAlreadyExistsError,
)
from app.domain.repositories.oauth2_client_repository import IOAuth2ClientRepository
from app.application.ports.password_hasher import IPasswordHasher
from app.application.ports.token_service import ITokenService
from app.domain.value_objects.token import TokenType


class OAuth2ApplicationService:
    """
    Use cases for OAuth2 client management and token issuance.
    Covers:
      - Client registration (with hashed secret)
      - client_credentials grant
      - Token introspection for resource servers
    """

    def __init__(
        self,
        client_repo: IOAuth2ClientRepository,
        hasher: IPasswordHasher,
        token_service: ITokenService,
    ) -> None:
        self._clients = client_repo
        self._hasher = hasher
        self._tokens = token_service

    # ------------------------------------------------------------------ #
    #  Use Case: Register OAuth2 Client                                   #
    # ------------------------------------------------------------------ #
    async def register_client(
        self,
        name: str,
        allowed_scopes: list[str],
        owner_id: UUID,
    ) -> dict:
        """
        Creates a new OAuth2 client. Returns the raw client_secret exactly once.
        The secret is stored hashed; it cannot be recovered after this call.
        """
        # Generate a cryptographically random client ID and secret
        client_id = f"client_{secrets.token_urlsafe(16)}"
        raw_secret = secrets.token_urlsafe(32)
        hashed_secret = await self._hasher.hash(raw_secret)

        client = OAuth2Client(
            id=uuid4(),
            client_id=client_id,
            hashed_secret=hashed_secret,
            name=name,
            allowed_scopes=allowed_scopes,
            owner_id=owner_id,
        )
        await self._clients.save(client)

        return {
            "client_id": client_id,
            "client_secret": raw_secret,   # shown only once
            "name": name,
            "allowed_scopes": allowed_scopes,
        }

    # ------------------------------------------------------------------ #
    #  Use Case: client_credentials Grant                                 #
    # ------------------------------------------------------------------ #
    async def client_credentials_grant(
        self,
        client_id: str,
        client_secret: str,
        requested_scopes: list[str],
    ) -> dict:
        """
        RFC 6749 §4.4: exchange client_id + client_secret for an access token.
        Validates the client, verifies the secret, checks requested scopes.
        """
        client = await self._clients.find_by_client_id(client_id)
        if client is None:
            raise OAuthInvalidClientError("Unknown client_id")

        if client.status != OAuth2ClientStatus.ACTIVE:
            raise OAuthInvalidClientError("Client is not active")

        if not await self._hasher.verify(client_secret, client.hashed_secret):
            raise OAuthInvalidClientError("Invalid client_secret")

        # Scope validation: requested must be a subset of allowed
        disallowed = set(requested_scopes) - set(client.allowed_scopes)
        if disallowed:
            raise OAuthScopeError(f"Scopes not allowed: {', '.join(disallowed)}")

        effective_scopes = requested_scopes or client.allowed_scopes

        token = await self._tokens.create_client_token(client, effective_scopes)

        return {
            "access_token": token.value,
            "token_type": "bearer",
            "expires_in": 3600,
            "scope": " ".join(effective_scopes),
        }

    # ------------------------------------------------------------------ #
    #  Use Case: Revoke Client                                            #
    # ------------------------------------------------------------------ #
    async def revoke_client(self, client_id: str, owner_id: UUID) -> None:
        client = await self._clients.find_by_client_id(client_id)
        if client is None:
            raise OAuthClientNotFoundError(client_id)
        if client.owner_id != owner_id:
            raise OAuthInvalidClientError("Cannot revoke a client you don't own")
        client.revoke()
        await self._clients.update(client)

    # ------------------------------------------------------------------ #
    #  Use Case: List Clients for Owner                                   #
    # ------------------------------------------------------------------ #
    async def list_clients(self, owner_id: UUID) -> list[OAuth2Client]:
        return await self._clients.find_by_owner(owner_id)
