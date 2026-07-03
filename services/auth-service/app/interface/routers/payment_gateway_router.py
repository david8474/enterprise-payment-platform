"""
FastAPI Interface Layer: Payment Gateway Router
Auth service as payment façade — validates RBAC then proxies to Payment Service.
All Pydantic validation + HTTP mapping lives here; no business logic.
"""
from __future__ import annotations
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from decimal import Decimal

from app.application.services.payment_gateway_service import PaymentGatewayApplicationService
from app.domain.entities.user import UserRole
from app.domain.exceptions import InsufficientPermissionsError, PaymentGatewayError
from app.domain.policies.rbac import PermissionDeniedError
from app.interface.dependencies import get_payment_gateway_service, get_current_user_claims

router = APIRouter(prefix="/gateway/payments", tags=["Payment Gateway"])


# ── Request / Response Schemas ───────────────────────────────────────

class CreatePaymentRequest(BaseModel):
    """
    Input schema for payment creation.
    Uses str for amount to preserve decimal precision — never float for money.
    """
    amount: str = Field(
        ...,
        pattern=r"^\d+(\.\d{1,4})?$",
        examples=["99.99"],
        description="Payment amount as decimal string (e.g. '99.99'). No floating point.",
    )
    currency: str = Field(
        ...,
        min_length=3,
        max_length=3,
        examples=["USD"],
        description="ISO 4217 currency code",
    )
    method: str = Field(
        ...,
        examples=["card"],
        description="Payment method: card | bank_transfer | wallet",
    )
    description: str = Field(default="", max_length=512)
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Unique key per payment attempt — prevents double charges on retry",
    )

    @field_validator("method")
    @classmethod
    def validate_method(cls, v: str) -> str:
        allowed = {"card", "bank_transfer", "wallet"}
        if v not in allowed:
            raise ValueError(f"method must be one of: {', '.join(allowed)}")
        return v


class PaymentResponse(BaseModel):
    id: str
    merchant_id: str
    customer_id: str
    amount: str
    currency: str
    method: str
    status: str
    idempotency_key: str
    description: str
    created_at: str


# ── Endpoints ────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Payment",
    description=(
        "Creates a new payment via the Payment Service. "
        "Requires MERCHANT or ADMIN role. "
        "Idempotency key prevents duplicate charges on retries."
    ),
)
async def create_payment(
    body: CreatePaymentRequest,
    claims: dict = Depends(get_current_user_claims),
    svc: PaymentGatewayApplicationService = Depends(get_payment_gateway_service),
) -> PaymentResponse:
    try:
        result = await svc.create_payment(
            caller_id=claims["sub"],
            caller_role=UserRole(claims["role"]),
            amount=body.amount,
            currency=body.currency,
            method=body.method,
            description=body.description,
            idempotency_key=body.idempotency_key,
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))
    except PaymentGatewayError as exc:
        raise HTTPException(exc.status_code, detail=str(exc))

    return PaymentResponse(**result)


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
    summary="Get Payment",
)
async def get_payment(
    payment_id: str,
    claims: dict = Depends(get_current_user_claims),
    svc: PaymentGatewayApplicationService = Depends(get_payment_gateway_service),
) -> PaymentResponse:
    try:
        result = await svc.get_payment(
            caller_id=claims["sub"],
            caller_role=UserRole(claims["role"]),
            payment_id=payment_id,
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))
    except PaymentGatewayError as exc:
        raise HTTPException(exc.status_code, detail=str(exc))

    return PaymentResponse(**result)


@router.post(
    "/{payment_id}/refund",
    response_model=PaymentResponse,
    summary="Refund Payment",
)
async def refund_payment(
    payment_id: str,
    claims: dict = Depends(get_current_user_claims),
    svc: PaymentGatewayApplicationService = Depends(get_payment_gateway_service),
) -> PaymentResponse:
    try:
        result = await svc.refund_payment(
            caller_id=claims["sub"],
            caller_role=UserRole(claims["role"]),
            payment_id=payment_id,
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc))
    except PaymentGatewayError as exc:
        raise HTTPException(exc.status_code, detail=str(exc))

    return PaymentResponse(**result)
