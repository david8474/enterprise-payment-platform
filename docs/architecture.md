# Architecture Guide

## Contents

1. [Clean Architecture Layers](#clean-architecture-layers)
2. [Domain-Driven Design Bounded Contexts](#domain-driven-design-bounded-contexts)
3. [SOLID Principles Applied](#solid-principles-applied)
4. [Inter-Service Communication](#inter-service-communication)
5. [Data Architecture](#data-architecture)
6. [Dependency Rule Enforcement](#dependency-rule-enforcement)

---

## Clean Architecture Layers

Each service is internally structured with four concentric layers. The **Dependency Rule** states that source code dependencies can only point inward. The domain layer knows nothing about FastAPI, PostgreSQL, or Redis.

```
  ╔══════════════════════════════════════╗
  ║  Interface Layer (HTTP handlers)     ║  ← knows FastAPI / Gin
  ║  ┌──────────────────────────────┐    ║
  ║  │  Application Layer (use cases)│   ║  ← knows domain, calls ports
  ║  │  ┌────────────────────────┐  │    ║
  ║  │  │  Domain Layer          │  │    ║  ← no imports from outer layers
  ║  │  │  (entities, value obj) │  │    ║
  ║  │  └────────────────────────┘  │    ║
  ║  └──────────────────────────────┘    ║
  ║  Infrastructure Layer (adapters)     ║  ← knows PostgreSQL / Redis / httpx
  ╚══════════════════════════════════════╝
```

### Auth Service Layer Breakdown

| Layer | Module | Contents |
|-------|--------|----------|
| **Domain** | `app/domain/` | `User` entity (lockout rules, password hashing contract), `Token` value object, `IUserRepository` port, `IPasswordHasher` port, `ITokenBlacklist` port, `RBACPolicy` |
| **Application** | `app/application/services/` | `AuthApplicationService` (register, login, refresh, logout, introspect), `OAuth2ApplicationService` (client_credentials grant), `PaymentGatewayApplicationService` |
| **Infrastructure** | `app/infrastructure/` | `PostgresUserRepository`, `JWTTokenService`, `BcryptPasswordHasher`, `RedisTokenBlacklist`, `HttpPaymentGateway` (with circuit breaker + retry) |
| **Interface** | `app/interface/` | `auth_router.py`, `oauth2_router.py`, `payment_gateway_router.py`, `RequestContextMiddleware`, `APIVersionMiddleware` |

### Payment Service Layer Breakdown

| Layer | Module | Contents |
|-------|--------|----------|
| **Domain** | `internal/domain/` | `Payment` aggregate root (state machine), `Money` value object, `PaymentRepository` interface, `EventPublisher` interface |
| **Application** | `internal/application/` | `PaymentService` (CreatePayment, GetPayment, ListPayments, CompletePayment, RefundPayment) |
| **Infrastructure** | `internal/infrastructure/` | `PostgresPaymentRepository`, `KafkaEventPublisher` |
| **Interface** | `internal/interfaces/` | `PaymentHandler`, `RegisterRoutes`, RFC 7807 error helpers |

---

## Domain-Driven Design Bounded Contexts

### Auth Bounded Context

The Auth context owns the **identity** problem domain entirely. No other service contains user registration, password hashing, or token lifecycle logic.

**Aggregate Root**: `User`
```
User
├── id: UUID
├── email: string (unique, validated)
├── hashed_password: string
├── role: UserRole (ADMIN | MERCHANT | CUSTOMER | SUPPORT)
├── is_active: bool
├── failed_login_attempts: int  ← lockout counter
├── locked_until: datetime      ← lockout expiry
└── Business rules:
    ├── lock after 5 failed attempts (30-minute lockout)
    ├── password min 12 chars, 1 uppercase, 1 digit
    └── email normalization (lowercase, strip)
```

**Value Object**: `Token`
```
Token
├── access_token: str  (JWT, 15-minute TTL)
├── refresh_token: str (JWT, 7-day TTL, single-use)
├── token_type: "bearer"
└── expires_at: ISO 8601 datetime
```

**Domain Ports** (interfaces the application calls):
- `IUserRepository` — CRUD for User; infrastructure provides `PostgresUserRepository`
- `IPasswordHasher` — infrastructure provides `BcryptPasswordHasher` (rounds=12 in prod)
- `ITokenService` — infrastructure provides `JWTTokenService`
- `ITokenBlacklist` — infrastructure provides `RedisTokenBlacklist`
- `IPaymentGateway` — infrastructure provides `HttpPaymentGateway` (with pybreaker + tenacity)

### Payment Bounded Context

The Payment context owns all financial transaction logic. It is intentionally ignorant of which user is authenticated — that concern belongs to Auth.

**Aggregate Root**: `Payment`
```
Payment
├── id: UUID
├── merchant_id: UUID  (extracted from JWT by Auth, passed as X-Merchant-ID header)
├── customer_id: UUID
├── amount: Money      ← value object; uses shopspring/decimal — never float64
│   ├── amount: decimal.Decimal
│   └── currency: string (ISO 4217, 3 chars)
├── method: PaymentMethod (card | bank_transfer | wallet)
├── status: PaymentStatus  ← enforced state machine
├── idempotency_key: string  ← prevents double-charge on retry
├── failure_reason: string
└── State machine transitions:
    ├── pending → processing  (Process())
    ├── processing → completed (Complete())
    ├── completed → refunded   (Refund())
    └── pending/processing → failed (Fail())
```

**Repository Interface**:
```go
type PaymentRepository interface {
    Save(ctx context.Context, p *Payment) error
    FindByID(ctx context.Context, id uuid.UUID) (*Payment, error)
    FindByIdempotencyKey(ctx context.Context, key string) (*Payment, error)
    ListByMerchant(ctx context.Context, merchantID uuid.UUID, limit, offset int) ([]*Payment, error)
    Update(ctx context.Context, p *Payment) error
}
```

---

## SOLID Principles Applied

### Single Responsibility

Each use case is a single method on the application service. `AuthApplicationService.login()` does exactly one thing: validate credentials and return tokens. It does not send emails, update audit logs, or rate-limit — those are separate concerns.

### Open/Closed

The domain is open for extension but closed for modification. Adding a new payment method (`MethodCrypto`) requires:
1. Adding the constant to `PaymentMethod` enum
2. Adding handling in `CreatePaymentCommand` validator
3. Zero changes to the domain entity or state machine

### Liskov Substitution

Any implementation of `IUserRepository` can replace `PostgresUserRepository` without breaking application logic. Test code uses `MockUserRepository`. Both satisfy the interface contract.

### Interface Segregation

Ports are narrow by design:
- `IPasswordHasher` has exactly two methods: `hash(plain) → hashed`, `verify(plain, hashed) → bool`
- `ITokenBlacklist` has: `blacklist(token, ttl)`, `is_blacklisted(token) → bool`
- No port forces callers to depend on methods they don't use

### Dependency Inversion

The application layer depends on abstract ports (`IUserRepository`), not concrete implementations (`PostgresUserRepository`). Concrete implementations are injected at startup via `dependencies.py` (FastAPI DI container) and `main.go` (Go wiring).

```python
# app/interface/dependencies.py — Composition Root
async def get_auth_service(request: Request) -> AuthApplicationService:
    return AuthApplicationService(
        user_repo=PostgresUserRepository(request.app.state.session_factory),
        password_hasher=BcryptPasswordHasher(),
        token_service=JWTTokenService(settings),
        token_blacklist=RedisTokenBlacklist(request.app.state.redis),
    )
```

---

## Inter-Service Communication

### Request Flow: Client → Payment

```
1. Client sends POST /api/v1/gateway/payments (JWT Bearer token)
   ↓
2. Kong validates JWT signature (shared HMAC secret), rate-limits, routes
   ↓
3. Auth Service /gateway/payments endpoint:
   a. Extracts claims from JWT (user_id, role)
   b. RBACPolicy checks payment:create permission
   c. Calls HttpPaymentGateway (retry=3, circuit breaker)
   d. Injects X-Merchant-ID, X-Request-ID, traceparent headers
   ↓
4. Payment Service /api/v1/payments:
   a. InterServiceAuth middleware validates JWT locally (no Auth roundtrip)
   b. Reads X-Merchant-ID from header (trusted, set by Auth)
   c. CreatePayment use case: validate → idempotency check → persist → Kafka publish
   ↓
5. Response propagates back with same traceparent
```

### Wire Contract

Both services share a common request/response contract. The Python side uses Pydantic; the Go side uses matching struct tags. The contract is documented in:
- Go: `internal/contract/wire_types.go`
- Python: `app/infrastructure/gateway/contract.py`

Key types:
```go
// CreatePaymentRequest (Go)
type CreatePaymentRequest struct {
    CustomerID     string `json:"customer_id" validate:"required,uuid4"`
    Amount         string `json:"amount"       validate:"required,decimal_positive"`
    Currency       string `json:"currency"     validate:"required,len=3"`
    Method         string `json:"method"       validate:"required,oneof=card bank_transfer wallet"`
    IdempotencyKey string `json:"idempotency_key" validate:"required,min=8,max=128"`
    Description    string `json:"description"  validate:"max=512"`
}
```

### Headers Propagated

| Header | Direction | Purpose |
|--------|-----------|---------|
| `Authorization: Bearer <jwt>` | Client → all services | User authentication |
| `X-Request-ID` | All hops | Correlates logs across services |
| `X-Merchant-ID` | Auth → Payment | Trusted merchant identity (validated by Auth) |
| `traceparent` | All hops | W3C TraceContext — OTel span propagation |
| `X-API-Version` | Response | Current API version echoed to client |
| `Idempotency-Key` | Payment response | Echoed back from idempotency key used |

### Circuit Breaker (Auth → Payment)

The `HttpPaymentGateway` in the Auth service uses `pybreaker` with `tenacity`:
- **3 retries** with exponential backoff on network errors and 5xx responses
- **4xx responses are never retried** (a 4xx means the request is wrong, not the server; retrying could cause double charges)
- Circuit opens after 5 consecutive failures; resets after 30 seconds
- All retry attempts carry the same `traceparent` header so the full retry sequence appears in one Jaeger trace

---

## Data Architecture

### Auth Database (`auth_db`)

```sql
-- Users table with lockout and audit fields
CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           VARCHAR(255) UNIQUE NOT NULL,
    hashed_password VARCHAR(255) NOT NULL,
    role            VARCHAR(20) NOT NULL DEFAULT 'customer',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- OAuth2 clients (machine-to-machine)
CREATE TABLE oauth2_clients (
    client_id       VARCHAR(64) PRIMARY KEY,
    client_secret   VARCHAR(255) NOT NULL,  -- bcrypt hashed
    name            VARCHAR(128) NOT NULL,
    owner_id        UUID REFERENCES users(id),
    allowed_scopes  TEXT[] NOT NULL,
    status          VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### Payment Database (`payment_db`)

```sql
-- Payments table with NUMERIC amount (never FLOAT)
CREATE TABLE payments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    merchant_id     UUID NOT NULL,
    customer_id     UUID NOT NULL,
    amount          NUMERIC(19,4) NOT NULL,  -- max 999,999,999,999,999.9999
    currency        CHAR(3) NOT NULL,
    method          VARCHAR(20) NOT NULL,
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,  -- prevents double charge
    description     VARCHAR(512),
    failure_reason  VARCHAR(512),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);

-- Audit trigger: every status change is logged immutably
CREATE TABLE payment_audit_log (
    id           BIGSERIAL PRIMARY KEY,
    payment_id   UUID NOT NULL REFERENCES payments(id),
    old_status   VARCHAR(20),
    new_status   VARCHAR(20) NOT NULL,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    changed_by   VARCHAR(255)  -- service name
);
```

### Redis Data Model

| Key pattern | TTL | Value | Purpose |
|-------------|-----|-------|---------|
| `blacklist:<jti>` | Token TTL | `"1"` | Revoked token blacklist |
| `refresh:<jti>` | 7 days | `user_id` | Refresh token → user mapping |
| `lockout:<user_id>` | 30 min | `attempt_count` | Login failure counter |

---

## Dependency Rule Enforcement

The Clean Architecture dependency rule is enforced by **package structure**, not by build tools. Any import that violates the rule will fail linting:

```
# golangci.yaml wrapcheck rule: errors from infra packages must be wrapped
# mypy --strict: catches infrastructure types leaking into domain signatures

# Forbidden import pattern (caught by golangci-lint unused + import cycle):
# domain/ must NOT import internal/infrastructure/
# domain/ must NOT import internal/application/
# application/ must NOT import internal/infrastructure/ (only via interfaces)
```

The Python service uses `mypy --strict` which will report a type error if infrastructure concrete types are used where abstract ports are expected.
