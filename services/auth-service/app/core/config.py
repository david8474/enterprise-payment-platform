"""
Configuration — Pydantic Settings (12-Factor App).
All secrets come from environment variables or a mounted .env file.
Never hardcode secrets. Each field documents its expected format.
"""
from __future__ import annotations
from functools import lru_cache
from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ── Service identity ─────────────────────────────────────────────
    service_name: str = "auth-service"
    environment: str = "production"          # production | staging | development
    debug: bool = False
    log_level: str = "INFO"

    # ── Database (PostgreSQL via asyncpg) ────────────────────────────
    # Format: postgresql+asyncpg://user:password@host:port/dbname
    database_url: str

    # ── Redis ────────────────────────────────────────────────────────
    # Format: redis://[:password@]host:port/db_number
    redis_url: str

    # ── JWT ──────────────────────────────────────────────────────────
    jwt_secret_key: str                       # min 32 chars; injected by Vault
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7

    # ── Upstream services ────────────────────────────────────────────
    payment_service_url: str = "http://payment-service:8080"
    # Short-lived service-to-service token; rotated via Vault dynamic secrets
    internal_service_token: str = ""

    # ── CORS ─────────────────────────────────────────────────────────
    allowed_origins: List[str] = ["*"]

    # ── Observability ────────────────────────────────────────────────
    otel_exporter_otlp_endpoint: str = "http://jaeger:4317"
    otel_service_name: str = "auth-service"

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("jwt_secret_key must be at least 32 characters")
        return v

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",          # silently ignore unknown env vars (from Vault injection)
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()
