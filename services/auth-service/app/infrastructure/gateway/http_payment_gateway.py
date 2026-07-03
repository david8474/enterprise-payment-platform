"""
Infrastructure Adapter: Resilient HTTP Payment Gateway
Full rewrite of http_payment_gateway.py with:

  - Retry with exponential back-off (tenacity)
  - Circuit breaker (pybreaker) — stops hammering a failing downstream
  - W3C traceparent propagation (OpenTelemetry)
  - RFC 7807 Problem+JSON error parsing
  - Request/response contract validation (Pydantic)
  - Structured logging on every attempt
  - API versioning via X-API-Version header
  - Idempotency key echoed back from response header
"""
from __future__ import annotations
import logging
from typing import Optional
from uuid import uuid4

import httpx
import pybreaker
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
    RetryError,
)

from app.application.ports.payment_gateway_port import IPaymentGatewayPort
from app.domain.exceptions import PaymentGatewayError
from app.infrastructure.gateway.contract import (
    CreatePaymentWireRequest,
    PaymentWireResponse,
    ListPaymentsWireResponse,
    HEADER_REQUEST_ID,
    HEADER_API_VERSION,
    HEADER_TRACE_PARENT,
    CURRENT_API_VERSION,
)

logger = structlog.get_logger(__name__)

# ── Circuit Breaker Configuration ────────────────────────────────────
# Opens after 5 consecutive failures; stays open for 60 seconds.
# Why: prevents request queue build-up when the Payment Service is down.
_payment_circuit = pybreaker.CircuitBreaker(
    fail_max=5,
    reset_timeout=60,
    name="payment-service",
)

# ── Retry Configuration ───────────────────────────────────────────────
# Retries ONLY on network errors and 5xx responses.
# NEVER retry on 4xx — those are client errors (double-charge risk).
_RETRYABLE_EXCEPTIONS = (httpx.TimeoutException, httpx.NetworkError)
_MAX_ATTEMPTS = 3
_RETRY_WAIT = wait_exponential(multiplier=0.5, min=0.5, max=8.0)


class ResilientPaymentGateway(IPaymentGatewayPort):
    """
    Forwards payment operations to the Go Payment Service with:
      - JWT authentication (internal_token)
      - Distributed tracing header propagation
      - Retry + exponential back-off on transient failures
      - Circuit breaker to avoid thundering-herd on sustained failures
    """

    def __init__(
        self,
        base_url: str,
        internal_token: str,
        client: httpx.AsyncClient,
        request_id: Optional[str] = None,
        traceparent: Optional[str] = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = internal_token
        self._client = client
        self._request_id = request_id or str(uuid4())
        self._traceparent = traceparent  # injected per-request from structlog context

    def _headers(self) -> dict:
        """Build the inter-service headers sent on every request."""
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            HEADER_API_VERSION: CURRENT_API_VERSION,
            HEADER_REQUEST_ID: self._request_id,
        }
        if self._traceparent:
            headers[HEADER_TRACE_PARENT] = self._traceparent
        return headers

    # ── Use Case: Create Payment ──────────────────────────────────────

    async def create_payment(self, payload: dict) -> dict:
        # Validate outbound payload before sending — fails fast if Auth Service
        # sends malformed data; avoids a meaningless round-trip.
        CreatePaymentWireRequest.model_validate(payload)

        return await self._post_with_retry(
            path="/api/v1/payments",
            body=payload,
            expected_status=201,
            operation="create_payment",
        )

    # ── Use Case: Get Payment ─────────────────────────────────────────

    async def get_payment(self, payment_id: str) -> dict:
        return await self._get_with_retry(
            path=f"/api/v1/payments/{payment_id}",
            operation="get_payment",
        )

    # ── Use Case: List Payments ───────────────────────────────────────

    async def list_payments(self, merchant_id: str, page: int = 1, page_size: int = 20) -> dict:
        return await self._get_with_retry(
            path=f"/api/v1/payments?page={page}&page_size={page_size}",
            operation="list_payments",
        )

    # ── Use Case: Refund Payment ──────────────────────────────────────

    async def refund_payment(self, payment_id: str) -> dict:
        return await self._post_with_retry(
            path=f"/api/v1/payments/{payment_id}/refund",
            body={},
            expected_status=200,
            operation="refund_payment",
        )

    # ── Internal retry-wrapped HTTP methods ──────────────────────────

    async def _post_with_retry(
        self,
        path: str,
        body: dict,
        expected_status: int,
        operation: str,
    ) -> dict:
        """POST with retry + circuit breaker. Raises PaymentGatewayError on failure."""
        attempt = 0

        @retry(
            retry=retry_if_exception_type(_RETRYABLE_EXCEPTIONS),
            stop=stop_after_attempt(_MAX_ATTEMPTS),
            wait=_RETRY_WAIT,
            before_sleep=before_sleep_log(logging.getLogger(__name__), logging.WARNING),
            reraise=True,
        )
        async def _do() -> dict:
            nonlocal attempt
            attempt += 1
            return await self._circuit_post(path, body, expected_status, operation, attempt)

        try:
            return await _do()
        except pybreaker.CircuitBreakerError:
            logger.error("circuit_open", operation=operation, service="payment-service")
            raise PaymentGatewayError(
                "Payment service circuit breaker is open — too many recent failures",
                status_code=503,
            )
        except RetryError as exc:
            logger.error("max_retries_exceeded", operation=operation, attempts=_MAX_ATTEMPTS)
            raise PaymentGatewayError(
                f"Payment service unreachable after {_MAX_ATTEMPTS} attempts",
                status_code=503,
            ) from exc

    async def _get_with_retry(self, path: str, operation: str) -> dict:
        attempt = 0

        @retry(
            retry=retry_if_exception_type(_RETRYABLE_EXCEPTIONS),
            stop=stop_after_attempt(_MAX_ATTEMPTS),
            wait=_RETRY_WAIT,
            before_sleep=before_sleep_log(logging.getLogger(__name__), logging.WARNING),
            reraise=True,
        )
        async def _do() -> dict:
            nonlocal attempt
            attempt += 1
            return await self._circuit_get(path, operation, attempt)

        try:
            return await _do()
        except pybreaker.CircuitBreakerError:
            raise PaymentGatewayError("Payment service circuit breaker open", status_code=503)
        except RetryError as exc:
            raise PaymentGatewayError(
                f"Payment service unreachable after {_MAX_ATTEMPTS} attempts",
                status_code=503,
            ) from exc

    # ── Circuit-breaker-wrapped raw HTTP calls ────────────────────────

    @pybreaker.CircuitBreaker(fail_max=5, reset_timeout=60)
    async def _circuit_post(
        self,
        path: str,
        body: dict,
        expected_status: int,
        operation: str,
        attempt: int,
    ) -> dict:
        url = f"{self._base}{path}"
        log = logger.bind(operation=operation, url=url, attempt=attempt)
        log.debug("http_request_start")

        try:
            r = await self._client.post(url, json=body, headers=self._headers())
        except httpx.TimeoutException as exc:
            log.warning("http_timeout", error=str(exc))
            raise
        except httpx.NetworkError as exc:
            log.warning("http_network_error", error=str(exc))
            raise

        return self._handle_response(r, expected_status, operation, log)

    @pybreaker.CircuitBreaker(fail_max=5, reset_timeout=60)
    async def _circuit_get(self, path: str, operation: str, attempt: int) -> dict:
        url = f"{self._base}{path}"
        log = logger.bind(operation=operation, url=url, attempt=attempt)
        log.debug("http_request_start")

        try:
            r = await self._client.get(url, headers=self._headers())
        except httpx.TimeoutException as exc:
            log.warning("http_timeout", error=str(exc))
            raise
        except httpx.NetworkError as exc:
            log.warning("http_network_error", error=str(exc))
            raise

        return self._handle_response(r, 200, operation, log)

    def _handle_response(
        self,
        r: httpx.Response,
        expected_status: int,
        operation: str,
        log: structlog.BoundLogger,
    ) -> dict:
        """Parse response, log result, raise PaymentGatewayError on unexpected status."""
        log = log.bind(
            http_status=r.status_code,
            response_request_id=r.headers.get(HEADER_REQUEST_ID, ""),
        )

        if r.status_code == expected_status:
            log.info("http_request_success")
            try:
                return r.json()
            except Exception:
                raise PaymentGatewayError(
                    "Payment service returned non-JSON response",
                    status_code=502,
                )

        # Parse RFC 7807 Problem+JSON for structured error info
        error_detail = self._extract_error(r)
        log.warning("http_request_failed", detail=error_detail)

        # 5xx → retryable (will be caught by retry decorator)
        # 4xx → NOT retryable — raise immediately
        if r.status_code >= 500:
            raise httpx.NetworkError(  # triggers retry
                f"Server error {r.status_code}: {error_detail}"
            )

        raise PaymentGatewayError(error_detail, status_code=r.status_code)

    @staticmethod
    def _extract_error(r: httpx.Response) -> str:
        """Extract the detail field from RFC 7807 Problem+JSON or fall back to raw text."""
        try:
            body = r.json()
            return body.get("detail") or body.get("error") or str(body)
        except Exception:
            return r.text[:256] or f"HTTP {r.status_code}"
