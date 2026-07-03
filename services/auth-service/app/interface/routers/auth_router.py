"""
FastAPI Interface Layer: Auth Router
Clean Architecture - Interface/Presentation Layer
Knows about HTTP; delegates all logic to the Application Service.
FastAPI schemas (Pydantic) are defined here — NOT used in domain.
"""
from __future__ import annotations
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, field_validator

from app.application.services.auth_service import AuthApplicationService
from app.domain.entities.user import UserRole
from app.domain.exceptions import (
    UserAlreadyExistsError,
    InvalidCredentialsError,
    AccountLockedError,
    AccountSuspendedError,
    TokenExpiredError,
    TokenInvalidError,
    UserNotFoundError,
)
from app.interface.dependencies import get_auth_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["authentication"])
bearer_scheme = HTTPBearer()


# ── Request / Response Schemas (Pydantic) ────────────────────────────── #

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    role: UserRole = UserRole.CUSTOMER

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 12:
            raise ValueError("Password must be at least 12 characters")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain an uppercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain a digit")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    expires_at: str


class RefreshRequest(BaseModel):
    refresh_token: str


class IntrospectResponse(BaseModel):
    sub: str
    email: str
    role: str
    active: bool


# ── Endpoints ────────────────────────────────────────────────────────── #

@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    svc: AuthApplicationService = Depends(get_auth_service),
) -> dict:
    try:
        user = await svc.register(body.email, body.password, body.role)
        return {"id": str(user.id), "email": user.email, "role": user.role.value}
    except UserAlreadyExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    svc: AuthApplicationService = Depends(get_auth_service),
) -> TokenResponse:
    try:
        return await svc.login(body.email, body.password)
    except InvalidCredentialsError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    except AccountLockedError as exc:
        raise HTTPException(status.HTTP_423_LOCKED, detail=str(exc))
    except AccountSuspendedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    body: RefreshRequest,
    svc: AuthApplicationService = Depends(get_auth_service),
) -> TokenResponse:
    try:
        return await svc.refresh_token(body.refresh_token)
    except (TokenExpiredError, TokenInvalidError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(exc))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    svc: AuthApplicationService = Depends(get_auth_service),
) -> None:
    await svc.logout(credentials.credentials)


@router.get("/introspect", response_model=IntrospectResponse)
async def introspect(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    svc: AuthApplicationService = Depends(get_auth_service),
) -> IntrospectResponse:
    try:
        return await svc.introspect(credentials.credentials)
    except (TokenExpiredError, TokenInvalidError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(exc))
