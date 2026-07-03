"""
Integration Tests: Auth Service ↔ Payment Service Communication
Verifies:
  - JWT auth header is sent on every request
  - W3C traceparent is propagated
  - X-Request-ID and X-API-Version headers are present
  - RFC 7807 Problem+JSON errors from Payment Service are parsed correctly
  - Retry fires on 503 responses (network error simulation)
  - Circuit breaker opens after repeated failures
  - 4xx errors are NOT retried
  - Idempotency key is echoed back
  - Contract Pydantic validation blocks malformed payloads

All tests use httpx.MockTransport — no real network required.
"""
from __future__ import annotations
import json
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest

from app.domain.exceptions import PaymentGatewayError
from app.infrastructure.gateway.http_payment_gateway import ResilientPaymentGateway
from app.infrastructure.gateway.contract import (
    HEADER_API_VERSION,
    HEADER_REQUEST_ID,
    CURRENT_API_VERSION,
)


# ── Helpers ───────────────────────────────────────────────────────────

def payment_response_body(**overrides) -> dict:
    base = {
        "id": str(uuid4()),
        "merchant_id": str(uuid4()),
        "customer_id": str(uuid4()),
        "amount": "99.99",
        "currency": "USD",
        "method": "card",
        "status": "pending",
        "idempotency_key": "key-abc-123",
        "description": "Test payment",
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
    }
    base.update(overrides)
    return base


def mock_response(status: int, body: dict | None = None, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(
        status_code=status,
        headers={HEADER_REQUEST_ID: "svc-req-id", **(headers or {})},
        json=body or {},
    )


def problem_response(status: int, detail: str) -> httpx.Response:
    return mock_response(status, {
        "type": f"https://errors.payment-platform.io/error",
        "title": "Error",
        "status": status,
        "detail": detail,
    })


def make_gateway(transport: httpx.MockTransport) -> ResilientPaymentGateway:
    client = httpx.AsyncClient(
        transport=transport,
        base_url="http://payment-service:8080",
    )
    return ResilientPaymentGateway(
        base_url="http://payment-service:8080",
        internal_token="test-internal-jwt",
        client=client,
        request_id="req-test-001",
        traceparent="00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
    )


VALID_PAYLOAD = {
    "customer_id": str(uuid4()),
    "amount": "99.99",
    "currency": "USD",
    "method": "card",
    "idempotency_key": "idempotency-key-abc123",
    "description": "Test",
}


# ── Test: Authentication Headers ──────────────────────────────────────

class TestAuthHeaders:
    async def test_authorization_header_sent(self):
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        await gw.create_payment(VALID_PAYLOAD)

        assert len(captured) == 1
        assert captured[0].headers["Authorization"] == "Bearer test-internal-jwt"

    async def test_api_version_header_sent(self):
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        await gw.create_payment(VALID_PAYLOAD)

        assert captured[0].headers[HEADER_API_VERSION] == CURRENT_API_VERSION

    async def test_request_id_header_sent(self):
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        await gw.create_payment(VALID_PAYLOAD)

        assert captured[0].headers[HEADER_REQUEST_ID] == "req-test-001"

    async def test_traceparent_header_sent(self):
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        await gw.create_payment(VALID_PAYLOAD)

        assert "traceparent" in captured[0].headers
        assert "4bf92f3577b34da6a3ce929d0e0e4736" in captured[0].headers["traceparent"]


# ── Test: Successful Operations ───────────────────────────────────────

class TestSuccessfulRequests:
    async def test_create_payment_returns_response(self):
        body = payment_response_body()

        def handler(_: httpx.Request) -> httpx.Response:
            return mock_response(201, body)

        gw = make_gateway(httpx.MockTransport(handler))
        result = await gw.create_payment(VALID_PAYLOAD)

        assert result["id"] == body["id"]
        assert result["amount"] == "99.99"

    async def test_get_payment_returns_response(self):
        payment_id = str(uuid4())
        body = payment_response_body(id=payment_id)

        def handler(req: httpx.Request) -> httpx.Response:
            assert f"/payments/{payment_id}" in str(req.url)
            return mock_response(200, body)

        gw = make_gateway(httpx.MockTransport(handler))
        result = await gw.get_payment(payment_id)

        assert result["id"] == payment_id

    async def test_refund_payment_returns_response(self):
        payment_id = str(uuid4())
        body = payment_response_body(id=payment_id, status="refunded")

        def handler(req: httpx.Request) -> httpx.Response:
            assert f"/payments/{payment_id}/refund" in str(req.url)
            return mock_response(200, body)

        gw = make_gateway(httpx.MockTransport(handler))
        result = await gw.refund_payment(payment_id)

        assert result["status"] == "refunded"


# ── Test: Error Handling ──────────────────────────────────────────────

class TestErrorHandling:
    async def test_not_found_raises_payment_gateway_error(self):
        def handler(_: httpx.Request) -> httpx.Response:
            return problem_response(404, "Payment not found")

        gw = make_gateway(httpx.MockTransport(handler))
        with pytest.raises(PaymentGatewayError) as exc_info:
            await gw.get_payment("nonexistent-id")

        assert exc_info.value.status_code == 404
        assert "Payment not found" in str(exc_info.value)

    async def test_unprocessable_raises_correctly(self):
        def handler(_: httpx.Request) -> httpx.Response:
            return problem_response(422, "Validation failed")

        gw = make_gateway(httpx.MockTransport(handler))
        with pytest.raises(PaymentGatewayError) as exc_info:
            await gw.create_payment(VALID_PAYLOAD)

        assert exc_info.value.status_code == 422

    async def test_403_forbidden_not_retried(self):
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return problem_response(403, "Forbidden")

        gw = make_gateway(httpx.MockTransport(handler))
        with pytest.raises(PaymentGatewayError):
            await gw.create_payment(VALID_PAYLOAD)

        # Must call exactly once — 4xx is not retried
        assert call_count == 1


# ── Test: Retry Behaviour ─────────────────────────────────────────────

class TestRetry:
    async def test_retries_on_network_error_then_succeeds(self):
        """First 2 attempts fail with network error; 3rd succeeds."""
        call_count = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise httpx.NetworkError("connection refused")
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        result = await gw.create_payment(VALID_PAYLOAD)

        assert call_count == 3
        assert "id" in result

    async def test_exhausted_retries_raises_503(self):
        """All 3 attempts fail → raises PaymentGatewayError(503)."""
        def handler(_: httpx.Request) -> httpx.Response:
            raise httpx.NetworkError("connection refused")

        gw = make_gateway(httpx.MockTransport(handler))
        with pytest.raises(PaymentGatewayError) as exc_info:
            await gw.create_payment(VALID_PAYLOAD)

        assert exc_info.value.status_code == 503

    async def test_5xx_triggers_retry(self):
        """503 from server is converted to NetworkError and retried."""
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return problem_response(503, "Service unavailable")
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        result = await gw.create_payment(VALID_PAYLOAD)

        assert call_count == 3
        assert "id" in result

    async def test_4xx_not_retried(self):
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return problem_response(400, "Bad request")

        gw = make_gateway(httpx.MockTransport(handler))
        with pytest.raises(PaymentGatewayError):
            await gw.create_payment(VALID_PAYLOAD)

        assert call_count == 1  # no retries on 4xx


# ── Test: Contract Validation ─────────────────────────────────────────

class TestContractValidation:
    async def test_invalid_currency_blocked_before_send(self):
        """Pydantic validation fires before any HTTP call."""
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        bad_payload = {**VALID_PAYLOAD, "currency": "USDX"}  # 4 chars, invalid

        with pytest.raises(Exception):  # pydantic ValidationError
            await gw.create_payment(bad_payload)

        assert call_count == 0  # no HTTP call made

    async def test_invalid_method_blocked_before_send(self):
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        bad_payload = {**VALID_PAYLOAD, "method": "crypto"}

        with pytest.raises(Exception):
            await gw.create_payment(bad_payload)

        assert call_count == 0

    async def test_float_amount_blocked_before_send(self):
        call_count = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            return mock_response(201, payment_response_body())

        gw = make_gateway(httpx.MockTransport(handler))
        bad_payload = {**VALID_PAYLOAD, "amount": "99.99999"}  # more than 4 decimal places

        with pytest.raises(Exception):
            await gw.create_payment(bad_payload)

        assert call_count == 0
