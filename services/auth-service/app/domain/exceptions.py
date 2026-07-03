"""
Domain Exception hierarchy for the Auth bounded context.
Using specific exceptions lets the application layer handle each case
without leaking infrastructure details to callers.
"""
# Re-export OAuth2/RBAC/Gateway exceptions so callers can import from one place.
from app.domain.exceptions_ext import (  # noqa: F401
    OAuthClientNotFoundError,
    OAuthClientAlreadyExistsError,
    OAuthInvalidClientError,
    OAuthScopeError,
    OAuthGrantNotSupportedError,
    InsufficientPermissionsError,
    PaymentGatewayError,
)


class AuthDomainError(Exception):
    """Base for all auth domain errors."""


class UserNotFoundError(AuthDomainError):
    def __init__(self, identifier: str):
        super().__init__(f"User not found: {identifier}")


class UserAlreadyExistsError(AuthDomainError):
    def __init__(self, email: str):
        super().__init__(f"User already exists: {email}")


class InvalidCredentialsError(AuthDomainError):
    def __init__(self):
        super().__init__("Invalid email or password")


class AccountLockedError(AuthDomainError):
    def __init__(self):
        super().__init__("Account is temporarily locked due to failed login attempts")


class AccountSuspendedError(AuthDomainError):
    def __init__(self):
        super().__init__("Account has been suspended")


class TokenExpiredError(AuthDomainError):
    def __init__(self):
        super().__init__("Token has expired")


class TokenInvalidError(AuthDomainError):
    def __init__(self):
        super().__init__("Token is invalid or has been revoked")
