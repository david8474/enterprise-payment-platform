"""
Application Ports (Interfaces) for infrastructure adapters.
These are dependency-inversion contracts owned by the application layer.
"""
from abc import ABC, abstractmethod


class IPasswordHasher(ABC):
    @abstractmethod
    async def hash(self, plain: str) -> str: ...

    @abstractmethod
    async def verify(self, plain: str, hashed: str) -> bool: ...
