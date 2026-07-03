"""
Infrastructure Adapter: PostgreSQL User Repository
Implements IUserRepository using SQLAlchemy async ORM.
Infrastructure layer — outermost ring; no domain logic here.
"""
from __future__ import annotations
import logging
from uuid import UUID
from typing import Optional

from sqlalchemy import select, insert, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.user import User, UserRole, UserStatus
from app.domain.repositories.user_repository import IUserRepository
from app.infrastructure.database.models import UserModel

logger = logging.getLogger(__name__)


class PostgresUserRepository(IUserRepository):
    """
    Adapter: translates between SQLAlchemy ORM models and domain entities.
    Anti-corruption layer — domain entities never know about ORM.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, user_id: UUID) -> Optional[User]:
        result = await self._session.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def find_by_email(self, email: str) -> Optional[User]:
        result = await self._session.execute(
            select(UserModel).where(UserModel.email == email)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def save(self, user: User) -> User:
        model = self._to_model(user)
        self._session.add(model)
        await self._session.flush()  # get generated values without committing
        return self._to_entity(model)

    async def update(self, user: User) -> User:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user.id)
            .values(
                status=user.status.value,
                failed_login_attempts=user.failed_login_attempts,
                locked_until=user.locked_until,
                updated_at=user.updated_at,
            )
        )
        return user

    async def delete(self, user_id: UUID) -> None:
        from sqlalchemy import delete as sql_delete
        await self._session.execute(
            sql_delete(UserModel).where(UserModel.id == user_id)
        )

    # --- Mapping helpers (Anti-Corruption Layer) -------------------------

    @staticmethod
    def _to_entity(model: UserModel) -> User:
        return User(
            id=model.id,
            email=model.email,
            hashed_password=model.hashed_password,
            role=UserRole(model.role),
            status=UserStatus(model.status),
            created_at=model.created_at,
            updated_at=model.updated_at,
            failed_login_attempts=model.failed_login_attempts,
            locked_until=model.locked_until,
        )

    @staticmethod
    def _to_model(user: User) -> UserModel:
        return UserModel(
            id=user.id,
            email=user.email,
            hashed_password=user.hashed_password,
            role=user.role.value,
            status=user.status.value,
            created_at=user.created_at,
            updated_at=user.updated_at,
            failed_login_attempts=user.failed_login_attempts,
            locked_until=user.locked_until,
        )
