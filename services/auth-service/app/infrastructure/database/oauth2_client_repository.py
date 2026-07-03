"""
Infrastructure Adapter: PostgreSQL OAuth2 Client Repository
Implements IOAuth2ClientRepository using SQLAlchemy async ORM.
"""
from __future__ import annotations
from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.oauth2_client import OAuth2Client, OAuth2ClientStatus
from app.domain.repositories.oauth2_client_repository import IOAuth2ClientRepository
from app.infrastructure.database.models import OAuth2ClientModel


class PostgresOAuth2ClientRepository(IOAuth2ClientRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_client_id(self, client_id: str) -> Optional[OAuth2Client]:
        result = await self._session.execute(
            select(OAuth2ClientModel).where(OAuth2ClientModel.client_id == client_id)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def find_by_owner(self, owner_id: UUID) -> List[OAuth2Client]:
        result = await self._session.execute(
            select(OAuth2ClientModel).where(OAuth2ClientModel.owner_id == owner_id)
        )
        return [self._to_entity(row) for row in result.scalars().all()]

    async def save(self, client: OAuth2Client) -> OAuth2Client:
        model = self._to_model(client)
        self._session.add(model)
        await self._session.flush()
        return client

    async def update(self, client: OAuth2Client) -> OAuth2Client:
        from sqlalchemy import update as sql_update
        await self._session.execute(
            sql_update(OAuth2ClientModel)
            .where(OAuth2ClientModel.client_id == client.client_id)
            .values(status=client.status.value, last_used_at=client.last_used_at)
        )
        return client

    @staticmethod
    def _to_entity(model: OAuth2ClientModel) -> OAuth2Client:
        return OAuth2Client(
            id=model.id,
            client_id=model.client_id,
            hashed_secret=model.hashed_secret,
            name=model.name,
            allowed_scopes=model.allowed_scopes or [],
            owner_id=model.owner_id,
            status=OAuth2ClientStatus(model.status),
            created_at=model.created_at,
            last_used_at=model.last_used_at,
        )

    @staticmethod
    def _to_model(client: OAuth2Client) -> OAuth2ClientModel:
        return OAuth2ClientModel(
            id=client.id,
            client_id=client.client_id,
            hashed_secret=client.hashed_secret,
            name=client.name,
            allowed_scopes=client.allowed_scopes,
            owner_id=client.owner_id,
            status=client.status.value,
            created_at=client.created_at,
            last_used_at=client.last_used_at,
        )
