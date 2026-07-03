"""
Domain Value Object: Token
Immutable; equality by value not identity.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class TokenType(str, Enum):
    ACCESS = "access"
    REFRESH = "refresh"


@dataclass(frozen=True)  # frozen=True enforces immutability
class Token:
    value: str
    token_type: TokenType
    expires_at: datetime
    subject: str  # user_id

    def is_expired(self) -> bool:
        return datetime.utcnow() > self.expires_at
