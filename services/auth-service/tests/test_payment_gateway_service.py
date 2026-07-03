"""
Integration-style Tests: Payment Gateway Application Service
Uses mocked IPaymentGatewayPort — no real HTTP calls.
Tests RBAC enforcement and delegation to the gateway port.
"""
import pytest
from unittest.mock import AsyncMock
from uuid import uuid4

from app.application.services.payment_gateway_service import PaymentGatewayApplicationService
from app.application.ports.payment_gateway_port import IPaymentGatewayPort
from app.domain.entities.user import UserRole
from app.domain.policies.rbac import PermissionDeniedError


SAMPLE_PAYMENT = {
    "id": str(uuid4()),
    "merchant_id": str(uuid4()),
    "customer_id": str(uuid4()),
    "amount": "99.99",
    "currency": "USD",
    "method": "card",
    "status": "pending",
    "idempotency_key": "key-123",
    "description": "Test",
    "created_at": "2024-01-01T00:00:00Z",
}


@pytest.fixture
def mock_gateway() -> IPaymentGatewayPort:
    gateway = AsyncMock(spec=IPaymentGatewayPort)
    gateway.create_payment.return_value = SAMPLE_PAYMENT
    gateway.get_payment.return_value = SAMPLE_PAYMENT
    gateway.refund_payment.return_value = {**SAMPLE_PAYMENT, "status": "refunded"}
    return gateway


@pytest.fixture
def payment_svc(mock_gateway: IPaymentGatewayPort) -> PaymentGatewayApplicationService:
    return PaymentGatewayApplicationService(gateway=mock_gateway)


class TestCreatePayment:
    async def test_merchant_can_create_payment(self, payment_svc, mock_gateway):
        result = await payment_svc.create_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.MERCHANT,
            amount="100.00",
            currency="USD",
            method="card",
            description="Test",
            idempotency_key="key-abc-123",
        )
        assert result["status"] == "pending"
        mock_gateway.create_payment.assert_called_once()

    async def test_admin_can_create_payment(self, payment_svc, mock_gateway):
        await payment_svc.create_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.ADMIN,
            amount="100.00",
            currency="USD",
            method="card",
            description="",
            idempotency_key="key-admin-1",
        )
        mock_gateway.create_payment.assert_called_once()

    async def test_customer_cannot_create_payment(self, payment_svc):
        with pytest.raises(PermissionDeniedError):
            await payment_svc.create_payment(
                caller_id=str(uuid4()),
                caller_role=UserRole.CUSTOMER,
                amount="100.00",
                currency="USD",
                method="card",
                description="",
                idempotency_key="key-cust",
            )

    async def test_service_role_cannot_create_payment(self, payment_svc):
        with pytest.raises(PermissionDeniedError):
            await payment_svc.create_payment(
                caller_id=str(uuid4()),
                caller_role=UserRole.SERVICE,
                amount="50.00",
                currency="EUR",
                method="wallet",
                description="",
                idempotency_key="key-svc",
            )

    async def test_empty_idempotency_key_gets_auto_generated(self, payment_svc, mock_gateway):
        await payment_svc.create_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.MERCHANT,
            amount="10.00",
            currency="GBP",
            method="bank_transfer",
            description="",
            idempotency_key="",
        )
        call_kwargs = mock_gateway.create_payment.call_args[0][0]
        assert len(call_kwargs["idempotency_key"]) > 0


class TestGetPayment:
    async def test_merchant_can_get_own_payment(self, payment_svc):
        result = await payment_svc.get_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.MERCHANT,
            payment_id="payment-id-1",
        )
        assert "id" in result

    async def test_service_can_read_all_payments(self, payment_svc):
        result = await payment_svc.get_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.SERVICE,
            payment_id="payment-id-1",
        )
        assert "id" in result


class TestRefundPayment:
    async def test_merchant_can_refund(self, payment_svc, mock_gateway):
        result = await payment_svc.refund_payment(
            caller_id=str(uuid4()),
            caller_role=UserRole.MERCHANT,
            payment_id="payment-id-1",
        )
        assert result["status"] == "refunded"

    async def test_customer_cannot_refund(self, payment_svc):
        with pytest.raises(PermissionDeniedError):
            await payment_svc.refund_payment(
                caller_id=str(uuid4()),
                caller_role=UserRole.CUSTOMER,
                payment_id="payment-id-1",
            )
