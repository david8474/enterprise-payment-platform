-- Payment Service DB Schema
-- Using explicit DDL (not ORM migrations) for auditability and review in financial systems.
-- Every column choice is intentional and documented.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";  -- for gen_random_uuid()

-- payments table: immutable ledger entries
-- Financial data is NEVER deleted; soft states are tracked via status column.
CREATE TABLE IF NOT EXISTS payments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    merchant_id     UUID NOT NULL,
    customer_id     UUID NOT NULL,

    -- NUMERIC for exact decimal arithmetic (never FLOAT in financial systems!)
    amount          NUMERIC(19, 4) NOT NULL CHECK (amount > 0),
    currency        CHAR(3) NOT NULL,  -- ISO 4217

    method          VARCHAR(50) NOT NULL,
    status          VARCHAR(50) NOT NULL DEFAULT 'pending',

    -- Idempotency key ensures exactly-once semantics on retries
    idempotency_key VARCHAR(255) UNIQUE NOT NULL,
    description     TEXT,
    metadata        JSONB DEFAULT '{}',

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ,
    failure_reason  TEXT,

    CONSTRAINT valid_status CHECK (
        status IN ('pending', 'processing', 'completed', 'failed', 'refunded')
    ),
    CONSTRAINT valid_method CHECK (
        method IN ('card', 'bank_transfer', 'wallet')
    )
);

-- Indexes for common query patterns
CREATE INDEX idx_payments_merchant_id ON payments(merchant_id, created_at DESC);
CREATE INDEX idx_payments_customer_id ON payments(customer_id, created_at DESC);
CREATE INDEX idx_payments_status ON payments(status) WHERE status NOT IN ('completed', 'failed');
CREATE INDEX idx_payments_idempotency ON payments(idempotency_key);

-- payment_audit_log: append-only change history for compliance (PCI-DSS requirement)
CREATE TABLE IF NOT EXISTS payment_audit_log (
    id              BIGSERIAL PRIMARY KEY,
    payment_id      UUID NOT NULL REFERENCES payments(id),
    old_status      VARCHAR(50),
    new_status      VARCHAR(50) NOT NULL,
    changed_by      VARCHAR(255),
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata        JSONB DEFAULT '{}'
);

CREATE INDEX idx_audit_payment_id ON payment_audit_log(payment_id, changed_at DESC);

-- Trigger: auto-log status transitions (PCI-DSS compliance)
CREATE OR REPLACE FUNCTION log_payment_status_change()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status IS DISTINCT FROM NEW.status THEN
        INSERT INTO payment_audit_log(payment_id, old_status, new_status, changed_at)
        VALUES (NEW.id, OLD.status, NEW.status, NOW());
    END IF;
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER payment_status_audit
BEFORE UPDATE ON payments
FOR EACH ROW EXECUTE FUNCTION log_payment_status_change();
