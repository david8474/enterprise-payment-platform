"""
Domain Repository Interface: IOAuth2ClientRepository
Port owned by the domain layer; infrastructure provides the implementation.
"""
from abc import ABC, abstractmethod
from typing import List, Optional
from uuid import UUID

from app.domain.entities.oauth2_client import OAuth2Client


class IOAuth2ClientRepository(ABC):
    @abstractmethod
    async def find_by_client_id(self, client_id: str) -> Optional[OAuth2Client]: ...

    @abstractmethod
    async def find_by_owner(self, owner_id: UUID) -> List[OAuth2Client]: ...

    @abstractmethod
    async def save(self, client: OAuth2Client) -> OAuth2Client: ...

    @abstractmethod
    async def update(self, client: OAuth2Client) -> OAuth2Client: ...
