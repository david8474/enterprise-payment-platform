"""
Application Port: ITokenService
Extended to support OAuth2 client credential tokens.
"""
from abc import ABC, abstractmethod
from typing import List
from app.domain.entities.user import User
from app.domain.entities.oauth2_client import OAuth2Client
from app.domain.value_objects.token import Token, TokenType


class ITokenService(ABC):
    @abstractmethod
    async def create_access_token(self, user: User) -> Token: ...

    @abstractmethod
    async def create_refresh_token(self, user: User) -> Token: ...

    @abstractmethod
    async def verify_token(self, token_str: str, token_type: TokenType) -> Token: ...

    @abstractmethod
    async def create_client_token(self, client: OAuth2Client, scopes: List[str]) -> Token: ...
