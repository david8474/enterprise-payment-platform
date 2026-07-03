"""
Infrastructure Adapter: Async DB Session Factory
Centralises engine creation so every request shares the connection pool.
The engine is created once at app startup (lifespan) and stored on app.state.
Using app.state avoids recreating the engine on every request (previous implementation).
"""
from __future__ import annotations
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def build_engine(settings: Settings) -> AsyncEngine:
    """
    Call once at startup. The engine manages a connection pool internally.
    pool_pre_ping=True: validates connections before using them (handles DB restarts).
    """
    return create_async_engine(
        settings.database_url,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        echo=settings.debug,
        future=True,
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )


async def get_db_session(session_factory: async_sessionmaker) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yields a transactional session per request."""
    async with session_factory() as session:
        async with session.begin():
            yield session
