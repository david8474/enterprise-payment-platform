-- Auth Service DB Schema

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS users (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email                   VARCHAR(255) UNIQUE NOT NULL,
    hashed_password         VARCHAR(255) NOT NULL,
    role                    VARCHAR(50) NOT NULL DEFAULT 'customer',
    status                  VARCHAR(50) NOT NULL DEFAULT 'pending_verification',
    failed_login_attempts   INTEGER NOT NULL DEFAULT 0,
    locked_until            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT valid_role CHECK (role IN ('admin', 'merchant', 'customer', 'service')),
    CONSTRAINT valid_status CHECK (status IN ('active', 'suspended', 'pending_verification'))
);

CREATE INDEX idx_users_email ON users(email);
CREATE INDEX idx_users_status ON users(status);
