"""
Wire Contract Mirror (Python side)
Pydantic types that exactly mirror contract/wire_types.go.
Both sides must stay in sync — any field change requires updating both files.
"""
from __future__ import annotations
from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator
import re

# ── Standard header names (must match Go constants) ───────────────────

HEADER_MERCHANT_ID     = "X-Merchant-ID"
HEADER_USER_ROLE       = "X-User-Role"
HEADER_REQUEST_ID      = "X-Request-ID"
HEADER_API_VERSION     = "X-API-Version"
HEADER_IDEMPOTENCY_KEY = "X-Idempotency-Key"
HEADER_TRACE_PARENT    = "traceparent"
HEADER_TRACE_STATE     = "tracestate"

CURRENT_API_VERSION = "v1"

# ── Request DTOs ──────────────────────────────────────────────────────

class CreatePaymentWireRequest(BaseModel):
    """Mirror of Go contract.CreatePaymentRequest."""
    customer_id: str = Field(..., description="UUID of the customer")
    amount: str = Field(
        ...,
        pattern=r"^\d+(\.\d{1,4})?$",
        description="Decimal string — never a float",
    )
    currency: str = Field(..., min_length=3, max_length=3)
    method: str = Field(..., description="card | bank_transfer | wallet")
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    description: str = Field(default="", max_length=512)

    @field_validator("method")
    @classmethod
    def validate_method(cls, v: str) -> str:
        if v not in {"card", "bank_transfer", "wallet"}:
            raise ValueError("method must be card, bank_transfer, or wallet")
        return v

# ── Response DTOs ─────────────────────────────────────────────────────

class PaymentWireResponse(BaseModel):
    """Mirror of Go contract.PaymentResponse."""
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
    updated_at: str
    completed_at: Optional[str] = None
    failure_reason: Optional[str] = None


class ListPaymentsWireResponse(BaseModel):
    data: list[PaymentWireResponse]
    total: int
    page: int
    page_size: int
    has_more: bool

# ── RFC 7807 Problem+JSON ─────────────────────────────────────────────

class ProblemDetail(BaseModel):
    """RFC 7807 problem detail — canonical error shape from both services."""
    type: str
    title: str
    status: int
    detail: str
    instance: Optional[str] = None
    extensions: Optional[dict[str, Any]] = None
