"""
Domain Exception Additions
Extends existing exceptions.py with OAuth2 and RBAC-specific errors.
These are domain exceptions — no HTTP codes, no FastAPI, no infrastructure.
"""

# ── OAuth2 domain exceptions ─────────────────────────────────────────────────

class OAuthClientNotFoundError(Exception):
    def __init__(self, client_id: str):
        super().__init__(f"OAuth2 client not found: {client_id}")


class OAuthClientAlreadyExistsError(Exception):
    def __init__(self, client_id: str):
        super().__init__(f"OAuth2 client already exists: {client_id}")


class OAuthInvalidClientError(Exception):
    def __init__(self, detail: str = "Invalid client credentials"):
        super().__init__(detail)


class OAuthScopeError(Exception):
    def __init__(self, detail: str = "Requested scope is not allowed"):
        super().__init__(detail)


class OAuthGrantNotSupportedError(Exception):
    def __init__(self, grant_type: str):
        super().__init__(f"Grant type not supported: {grant_type}")


# ── RBAC domain exceptions ────────────────────────────────────────────────────

class InsufficientPermissionsError(Exception):
    def __init__(self, detail: str = "Insufficient permissions"):
        super().__init__(detail)


# ── Payment gateway exceptions ────────────────────────────────────────────────

class PaymentGatewayError(Exception):
    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.status_code = status_code
