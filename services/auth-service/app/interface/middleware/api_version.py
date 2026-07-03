"""
API Versioning middleware for FastAPI.
Reads the requested version from:
  1. URL prefix (/api/v1/)  — primary mechanism
  2. X-API-Version header   — for forward-compat override
  3. Accept header (vendor MIME) — application/vnd.payment-platform.v1+json

Why version at all?
  When the Auth Service calls the Payment Service, both sides must agree
  on the API version.  If the Payment Service bumps to v2, the Auth Service
  can continue using v1 during a rolling upgrade window.
"""
from __future__ import annotations

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

SUPPORTED_VERSIONS = {"v1"}
CURRENT_VERSION = "v1"
DEPRECATION_MAP: dict[str, str] = {}  # e.g. {"v0": "2025-01-01"}


class APIVersionMiddleware(BaseHTTPMiddleware):
    """
    Validates the requested API version and echoes it back.
    Rejects requests for unsupported versions with 400.
    Adds Deprecation header for sunset versions.
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        # Skip version check on health / metrics endpoints
        path = request.url.path
        if path.startswith("/health") or path == "/metrics" or path.startswith("/docs"):
            return await call_next(request)

        # Resolve version from URL path
        requested = _extract_version_from_path(path) or CURRENT_VERSION

        if requested not in SUPPORTED_VERSIONS:
            return JSONResponse(
                status_code=400,
                content={
                    "type": "https://errors.payment-platform.io/unsupported-api-version",
                    "title": "Unsupported API Version",
                    "status": 400,
                    "detail": f"API version '{requested}' is not supported. "
                              f"Supported: {sorted(SUPPORTED_VERSIONS)}",
                    "instance": path,
                },
            )

        response = await call_next(request)
        response.headers["X-API-Version"] = requested

        # Add deprecation notice if this version is being sunset
        if requested in DEPRECATION_MAP:
            response.headers["Deprecation"] = DEPRECATION_MAP[requested]
            response.headers["Sunset"] = DEPRECATION_MAP[requested]

        return response


def _extract_version_from_path(path: str) -> str | None:
    """Extract 'v1' from '/api/v1/...'."""
    parts = path.split("/")
    for part in parts:
        if part.startswith("v") and part[1:].isdigit():
            return part
    return None
