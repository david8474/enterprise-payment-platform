"""
FastAPI Interface Layer: OAuth2 Router
RFC 6749 §4.4 client_credentials grant + client management endpoints.
The /token endpoint uses application/x-www-form-urlencoded (OAuth2 standard).
"""
from __future__ import annotations
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from typing import List

from app.application.services.oauth2_service import OAuth2ApplicationService
from app.domain.exceptions import (
    OAuthInvalidClientError,
    OAuthScopeError,
    OAuthClientNotFoundError,
    TokenInvalidError,
    TokenExpiredError,
)
from app.interface.dependencies import get_oauth2_service, get_current_user_id

router = APIRouter(prefix="/oauth2", tags=["OAuth2"])
bearer_scheme = HTTPBearer(auto_error=False)


# ── Schemas ───────────────────────────────────────────────────────────

class ClientRegistrationRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128, examples=["My Payment App"])
    allowed_scopes: List[str] = Field(
        default=["payment:create", "payment:read:own"],
        examples=[["payment:create", "payment:read:own"]],
    )


class ClientRegistrationResponse(BaseModel):
    client_id: str
    client_secret: str = Field(description="Shown only once — store it securely")
    name: str
    allowed_scopes: List[str]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 3600
    scope: str


class ClientListItem(BaseModel):
    client_id: str
    name: str
    allowed_scopes: List[str]
    status: str


# ── Endpoints ─────────────────────────────────────────────────────────

@router.post(
    "/clients",
    response_model=ClientRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register OAuth2 Client",
    description=(
        "Registers a new machine-to-machine OAuth2 client. "
        "Returns the `client_secret` exactly once — store it immediately."
    ),
)
async def register_client(
    body: ClientRegistrationRequest,
    owner_id: UUID = Depends(get_current_user_id),
    svc: OAuth2ApplicationService = Depends(get_oauth2_service),
) -> ClientRegistrationResponse:
    result = await svc.register_client(
        name=body.name,
        allowed_scopes=body.allowed_scopes,
        owner_id=owner_id,
    )
    return ClientRegistrationResponse(**result)


@router.post(
    "/token",
    response_model=TokenResponse,
    summary="OAuth2 Token (client_credentials)",
    description=(
        "RFC 6749 §4.4 client_credentials grant. "
        "Submit `client_id`, `client_secret`, `grant_type=client_credentials` "
        "as `application/x-www-form-urlencoded`."
    ),
)
async def token(
    grant_type: str = Form(..., examples=["client_credentials"]),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    scope: str = Form(default=""),
    svc: OAuth2ApplicationService = Depends(get_oauth2_service),
) -> TokenResponse:
    if grant_type != "client_credentials":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported grant_type: {grant_type}",
        )

    requested_scopes = [s for s in scope.split() if s]
    try:
        result = await svc.client_credentials_grant(client_id, client_secret, requested_scopes)
    except OAuthInvalidClientError as exc:
        # RFC 6749: return 401 with WWW-Authenticate header for invalid client
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Basic"},
        )
    except OAuthScopeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return TokenResponse(**result)


@router.get(
    "/clients",
    response_model=List[ClientListItem],
    summary="List My OAuth2 Clients",
)
async def list_clients(
    owner_id: UUID = Depends(get_current_user_id),
    svc: OAuth2ApplicationService = Depends(get_oauth2_service),
) -> List[ClientListItem]:
    clients = await svc.list_clients(owner_id)
    return [
        ClientListItem(
            client_id=c.client_id,
            name=c.name,
            allowed_scopes=c.allowed_scopes,
            status=c.status.value,
        )
        for c in clients
    ]


@router.delete(
    "/clients/{client_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke OAuth2 Client",
)
async def revoke_client(
    client_id: str,
    owner_id: UUID = Depends(get_current_user_id),
    svc: OAuth2ApplicationService = Depends(get_oauth2_service),
) -> None:
    try:
        await svc.revoke_client(client_id, owner_id)
    except OAuthClientNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    except OAuthInvalidClientError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))
