"""
Infrastructure Adapter: SQLAlchemy ORM Models (extended)
Adds OAuth2Client model alongside the existing User model.
"""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class UserModel(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False, default="customer")
    status = Column(String(50), nullable=False, default="pending_verification")
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class OAuth2ClientModel(Base):
    """
    Stores OAuth2 client registrations.
    client_secret is hashed (bcrypt) — the raw value is shown only at creation.
    allowed_scopes is a JSON array for schema flexibility.
    """
    __tablename__ = "oauth2_clients"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(String(128), unique=True, nullable=False, index=True)
    hashed_secret = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    allowed_scopes = Column(JSON, nullable=False, default=list)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    status = Column(String(50), nullable=False, default="active")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_used_at = Column(DateTime, nullable=True)
