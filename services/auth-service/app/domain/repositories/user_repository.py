"""
Domain Repository Interface: IUserRepository
Clean Architecture - Domain Layer
Defines the contract; the infrastructure layer implements it.
Dependency Inversion Principle: high-level modules depend on abstractions.
"""
from abc import ABC, abstractmethod
from uuid import UUID
from typing import Optional
from app.domain.entities.user import User


class IUserRepository(ABC):
    """
    Port (in Hexagonal Architecture terms).
    The domain owns this interface; infrastructure adapts to it.
    """

    @abstractmethod
    async def find_by_id(self, user_id: UUID) -> Optional[User]:
        ...

    @abstractmethod
    async def find_by_email(self, email: str) -> Optional[User]:
        ...

    @abstractmethod
    async def save(self, user: User) -> User:
        ...

    @abstractmethod
    async def update(self, user: User) -> User:
        ...

    @abstractmethod
    async def delete(self, user_id: UUID) -> None:
        ...
