"""
Application Port: ITokenBlacklist
Used for token revocation (logout + refresh rotation).
"""
from abc import ABC, abstractmethod


class ITokenBlacklist(ABC):
    @abstractmethod
    async def blacklist(self, token: str, ttl_seconds: int) -> None: ...

    @abstractmethod
    async def is_blacklisted(self, token: str) -> bool: ...
