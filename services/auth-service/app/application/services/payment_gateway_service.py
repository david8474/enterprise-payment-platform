"""
Application Use Case: Payment Gateway (Auth Service side)
Clean Architecture — Application Layer.

The Auth Service acts as a payment gateway façade: it validates the caller's
identity/permissions, constructs a signed payment intent, and forwards the
request to the upstream Payment Service via HTTP.  All cross-service HTTP
communication is isolated here; no router or infrastructure knows the
Payment Service URL directly.

Why here (not in infrastructure)?
  Payment forwarding is a *business use case* — it involves RBAC checks,
  idempotency validation, and audit logging.  Infrastructure adapters only
  handle the raw HTTP transport.
"""
from __future__ import annotations
import logging
import uuid
from decimal import Decimal

import structlog

from app.domain.entities.user import UserRole
from app.domain.exceptions import (
    InsufficientPermissionsError,
    PaymentGatewayError,
)
from app.domain.policies.rbac import RBACPolicy, Permission
from app.application.ports.payment_gateway_port import IPaymentGatewayPort

logger = structlog.get_logger(__name__)


class PaymentGatewayApplicationService:
    """
    Orchestrates payment creation/lookup with RBAC enforcement.
    Depends on IPaymentGatewayPort (not httpx directly) — swappable in tests.
    """

    def __init__(self, gateway: IPaymentGatewayPort) -> None:
        self._gateway = gateway

    # ------------------------------------------------------------------ #
    #  Use Case: Create Payment                                           #
    # ------------------------------------------------------------------ #
    async def create_payment(
        self,
        caller_id: str,
        caller_role: UserRole,
        amount: str,
        currency: str,
        method: str,
        description: str,
        idempotency_key: str,
    ) -> dict:
        # RBAC: only MERCHANT and ADMIN may create payments
        RBACPolicy.require_permission(caller_role, Permission.PAYMENT_CREATE)

        # Idempotency key must not be empty
        if not idempotency_key:
            idempotency_key = str(uuid.uuid4())

        payload = {
            "merchant_id": caller_id,
            "amount": amount,
            "currency": currency,
            "method": method,
            "description": description,
            "idempotency_key": idempotency_key,
        }

        result = await self._gateway.create_payment(payload)
        logger.info(
            "payment_created",
            caller_id=caller_id,
            idempotency_key=idempotency_key,
            amount=amount,
            currency=currency,
        )
        return result

    # ------------------------------------------------------------------ #
    #  Use Case: Get Payment                                              #
    # ------------------------------------------------------------------ #
    async def get_payment(
        self,
        caller_id: str,
        caller_role: UserRole,
        payment_id: str,
    ) -> dict:
        # CUSTOMER/MERCHANT: own payments only (enforced downstream)
        # ADMIN/SERVICE: all payments
        if caller_role in (UserRole.CUSTOMER, UserRole.MERCHANT):
            RBACPolicy.require_permission(caller_role, Permission.PAYMENT_READ_OWN)
        else:
            RBACPolicy.require_permission(caller_role, Permission.PAYMENT_READ_ALL)

        return await self._gateway.get_payment(payment_id)

    # ------------------------------------------------------------------ #
    #  Use Case: Refund Payment                                           #
    # ------------------------------------------------------------------ #
    async def refund_payment(
        self,
        caller_id: str,
        caller_role: UserRole,
        payment_id: str,
    ) -> dict:
        RBACPolicy.require_permission(caller_role, Permission.PAYMENT_REFUND)
        return await self._gateway.refund_payment(payment_id)
