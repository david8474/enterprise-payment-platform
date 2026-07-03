"""
FastAPI Middleware: Request ID + Structured Logging Context

Every request gets a unique X-Request-ID header (generated if absent).
The request ID is injected into the structlog context for the duration of
the request, so every log line from that request carries the same ID.
This enables log correlation across distributed traces without a tracing backend.
"""
from __future__ import annotations
import time
import uuid

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

logger = structlog.get_logger()


class RequestContextMiddleware(BaseHTTPMiddleware):
    """
    Per-request middleware that:
      1. Assigns / propagates X-Request-ID
      2. Binds request_id, method, path to the structlog context
      3. Logs request start + end with latency and status
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

        # Bind to structlog context for this coroutine's lifetime
        with structlog.contextvars.bound_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        ):
            start = time.perf_counter()
            logger.debug("request_started")

            response: Response = await call_next(request)

            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "request_finished",
                status=response.status_code,
                duration_ms=duration_ms,
            )

            # Echo the request ID back so clients can correlate
            response.headers["X-Request-ID"] = request_id
            return response
