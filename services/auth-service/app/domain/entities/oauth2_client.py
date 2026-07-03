"""
Domain Entity: OAuth2Client
Aggregate root for the OAuth2 bounded context within Auth Service.
Represents machine-to-machine API clients (client_credentials grant).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List
from uuid import UUID, uuid4


class OAuth2ClientStatus(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"


@dataclass
class OAuth2Client:
    """OAuth2 client aggregate root."""
    id: UUID = field(default_factory=uuid4)
    client_id: str = ""           # public identifier (e.g. "client_abc123")
    hashed_secret: str = ""       # bcrypt hash; raw secret shown only at creation
    name: str = ""                # human-readable label
    allowed_scopes: List[str] = field(default_factory=list)
    owner_id: UUID = field(default_factory=uuid4)  # user who owns this client
    status: OAuth2ClientStatus = OAuth2ClientStatus.ACTIVE
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_used_at: datetime | None = None

    def revoke(self) -> None:
        """Domain rule: revocation is terminal — no re-activation."""
        self.status = OAuth2ClientStatus.REVOKED

    def is_active(self) -> bool:
        return self.status == OAuth2ClientStatus.ACTIVE

    def record_usage(self) -> None:
        self.last_used_at = datetime.utcnow()
