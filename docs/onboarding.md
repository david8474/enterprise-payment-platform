# Developer Onboarding Guide

Welcome to the Payment Platform. This guide gets you from zero to your first merged PR.

## Contents

1. [Environment Setup](#environment-setup)
2. [Codebase Tour](#codebase-tour)
3. [Running the Platform](#running-the-platform)
4. [Making Your First Change](#making-your-first-change)
5. [Testing Guide](#testing-guide)
6. [Coding Conventions](#coding-conventions)
7. [PR Workflow](#pr-workflow)
8. [Debugging Tips](#debugging-tips)
9. [Common Mistakes](#common-mistakes)

---

## Environment Setup

### Tools to install

```bash
# macOS (homebrew)
brew install docker git python@3.12 go golangci-lint cosign k6

# Or install Go manually
go install golang.org/dl/go1.23.0@latest

# Python virtual environment manager
pip install uv  # faster than pip, handles venvs

# Verify versions
docker --version          # ≥ 24.0
python3 --version         # 3.12.x
go version                # 1.23.x
golangci-lint --version   # 1.59.x
```

### IDE setup

**VSCode** (recommended):
```bash
# Install extensions
code --install-extension ms-python.python
code --install-extension ms-python.mypy-type-checker
code --install-extension golang.go
code --install-extension redhat.vscode-yaml
code --install-extension ms-kubernetes-tools.vscode-kubernetes-tools
```

Add to `.vscode/settings.json`:
```json
{
  "python.defaultInterpreterPath": "./services/auth-service/.venv/bin/python",
  "mypy-type-checker.args": ["--strict", "--ignore-missing-imports"],
  "[python]": { "editor.formatOnSave": true, "editor.defaultFormatter": "charliermarsh.ruff" },
  "go.lintTool": "golangci-lint",
  "go.lintFlags": ["--config=../../.golangci.yaml"]
}
```

**GoLand / PyCharm**: import the project root; the IDE auto-discovers `go.mod` and `pyproject.toml`.

---

## Codebase Tour

```
payment-platform/
│
├── .github/
│   ├── workflows/
│   │   ├── ci-cd.yaml          ← Main pipeline (lint → test → build → deploy)
│   │   └── release.yaml        ← Semantic versioning on main pushes
│   ├── dependabot.yaml         ← Weekly dep updates for Go, pip, Docker, Actions
│   └── SECRETS.md              ← How to configure GitHub secrets
│
├── services/
│   ├── auth-service/           ← Python 3.12 / FastAPI
│   │   ├── app/
│   │   │   ├── domain/         ← User entity, Token VO, RBAC, ports (interfaces)
│   │   │   ├── application/    ← Use cases: login, register, refresh, OAuth2
│   │   │   ├── infrastructure/ ← Postgres, Redis, bcrypt, JWT, HTTP gateway
│   │   │   └── interface/      ← FastAPI routers, middleware, DI container
│   │   └── tests/              ← 86 unit tests (fakeredis, mock repos)
│   │
│   └── payment-service/        ← Go 1.23 / Gin
│       ├── cmd/server/main.go  ← Startup wiring: DB, OTel, middleware, graceful shutdown
│       └── internal/
│           ├── domain/         ← Payment aggregate, Money VO, state machine
│           ├── application/    ← Use cases: CreatePayment, CompletePayment, Refund
│           ├── infrastructure/ ← Postgres (pgx), Kafka (kafka-go)
│           ├── interfaces/     ← Gin handlers, route registration
│           ├── middleware/     ← RequestID, OTel, JWT auth, structured logger
│           ├── tracing/        ← OTel SDK setup
│           └── validator/      ← Custom validators (decimal_positive)
│
├── infrastructure/
│   ├── k8s/
│   │   ├── base/               ← Shared K8s resources (namespace, RBAC, configmaps)
│   │   ├── auth-service/       ← Deployment, Service, HPA, PDB
│   │   ├── payment-service/    ← Deployment, Service, HPA, PDB
│   │   ├── databases/          ← PostgreSQL + Redis StatefulSets
│   │   ├── kong/               ← API Gateway deployment
│   │   ├── networking/         ← Ingress, NetworkPolicies, cert-manager
│   │   └── overlays/
│   │       ├── staging/        ← Fewer replicas, debug logging
│   │       └── production/     ← Full replicas, strict PDBs
│   │
│   └── monitoring/
│       ├── prometheus.yaml           ← Scrape config
│       ├── recording_rules/          ← Pre-computed SLO metrics
│       ├── alerts/payment_alerts.yaml ← 24 alert rules
│       ├── alertmanager.yaml         ← Routing to PagerDuty / Slack
│       ├── otel-collector.yaml       ← Tail sampling, Jaeger fan-out
│       ├── loki-promtail.yaml        ← Log aggregation stack
│       ├── grafana-dashboards.yaml   ← 3 dashboards as ConfigMaps
│       └── grafana-provisioning.yaml ← Datasource links (Prom→Jaeger→Loki)
│
├── tests/load/
│   └── smoke.js               ← k6 smoke test (runs in CI after staging deploy)
│
└── docs/                      ← You are here
    ├── architecture.md
    ├── api-reference.md
    ├── deployment-guide.md
    ├── security.md
    ├── scalability.md
    ├── onboarding.md           ← This file
    └── runbooks/
```

---

## Running the Platform

### First run (≤ 15 minutes)

```bash
# 1. Clone
git clone https://github.com/your-org/payment-platform.git
cd payment-platform

# 2. Configure
cp .env.example .env
# Edit .env: set JWT_SECRET_KEY to output of:
python3 -c "import secrets; print(secrets.token_hex(32))"

# 3. Start databases
docker compose --profile infra up -d
sleep 10  # wait for postgres to initialise

# 4. Run migrations
cd services/auth-service
pip install uv && uv venv .venv && source .venv/bin/activate
uv pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
cd ../..

# 5. Start everything
docker compose --profile full --profile obs up -d

# 6. Verify
curl http://localhost:8000/health/ready   # → {"status":"ready","checks":{"database":"ok","redis":"ok"}}
curl http://localhost:8080/health/ready   # → {"status":"ok"}
```

### Auth service (Python) — running locally without Docker

```bash
cd services/auth-service
source .venv/bin/activate

# Run (requires infra containers from step 3 above)
DATABASE_URL="postgresql+asyncpg://auth_user:change_me_auth_db@localhost:5432/auth_db" \
REDIS_URL="redis://localhost:6379/0" \
JWT_SECRET_KEY="$(python3 -c "import secrets; print(secrets.token_hex(32))")" \
PAYMENT_SERVICE_URL="http://localhost:8080" \
uvicorn app.main:app --reload --port 8000 --log-level debug
```

### Payment service (Go) — running locally without Docker

```bash
cd services/payment-service

# One-time: install air for live reload
go install github.com/air-verse/air@latest

DATABASE_URL="postgres://pay_user:change_me_pay_db@localhost:5432/payment_db" \
JWT_SECRET_KEY="same-key-as-auth-service" \
KAFKA_BROKERS="localhost:9092" \
DEBUG=true \
air   # hot-reloads on file save
```

---

## Making Your First Change

### Pattern: adding a new auth endpoint

1. **Add domain logic first (if needed)**  
   Edit `app/domain/entities/user.py` or `app/domain/exceptions.py`. Domain has no external imports.

2. **Add the use case to the application service**  
   Edit `app/application/services/auth_service.py`. The application service only calls ports (interfaces); it never imports infrastructure directly.

3. **Add the HTTP endpoint**  
   Edit `app/interface/routers/auth_router.py`. Define the Pydantic request/response schemas in the router. Map domain exceptions to HTTP status codes here.

4. **Write a test**  
   Add to `tests/test_auth_service.py`. Use `MockUserRepository` (already defined in `conftest.py`); never hit a real database in a unit test.

5. **Run the tests**
   ```bash
   pytest tests/ -v -k "test_your_new_case"
   ```

### Pattern: adding a new payment endpoint (Go)

1. **Add to domain if it's a state transition**  
   Edit `internal/domain/payment.go`. State machine methods only manipulate struct fields and return `error`.

2. **Add the use case**  
   Edit `internal/application/payment_service.go`. Only calls `PaymentRepository` interface.

3. **Add the HTTP handler**  
   Edit `internal/interfaces/payment_handler.go`. Register the route in `RegisterRoutes`.

4. **Write a test**  
   Add to `internal/interfaces/payment_handler_test.go`. Use `httptest.NewRecorder()` and a mock repository.

5. **Run the tests**
   ```bash
   go test ./... -run TestYourCase -v
   ```

---

## Testing Guide

### Auth Service (Python)

```bash
cd services/auth-service

# Run all tests
pytest tests/ -v

# Run with coverage (must be ≥ 80%)
pytest tests/ --cov=app --cov-report=term-missing --cov-fail-under=80

# Run a specific test
pytest tests/test_auth_service.py::TestAuthService::test_login_success -v

# Run with fake redis (default — no real Redis needed)
pytest tests/ -v  # fakeredis[aioredis] is used automatically via conftest.py
```

**Test structure:**
- `tests/conftest.py` — fixtures: `mock_user_repo`, `mock_hasher`, `fakeredis`, `auth_service`
- `tests/test_auth_service.py` — unit tests for all use cases
- `tests/test_rbac_policy.py` — permission matrix tests
- `tests/test_payment_gateway_integration.py` — httpx MockTransport tests for gateway

**Writing a new test:**
```python
# tests/test_auth_service.py
class TestLogin:
    async def test_locked_account_raises(self, auth_service, mock_user_repo):
        """Account locked after 5 failed attempts raises AccountLockedError."""
        user = UserFactory.build(failed_login_attempts=5, locked_until=future_datetime())
        mock_user_repo.find_by_email.return_value = user

        with pytest.raises(AccountLockedError):
            await auth_service.login("user@example.com", "any-password")
```

### Payment Service (Go)

```bash
cd services/payment-service

# Run all tests
go test ./... -v

# Run with race detector (required for CI)
go test -race ./... -v

# Run a specific test
go test ./internal/interfaces/... -run TestCreatePayment_Idempotency -v

# Show coverage
go test ./... -coverprofile=coverage.out
go tool cover -html=coverage.out  # opens browser
```

**Test structure:**
- `internal/interfaces/payment_handler_test.go` — HTTP handler tests with `httptest`
- Tests use mock repositories implementing `PaymentRepository` interface

**Writing a new handler test:**
```go
func TestRefundPayment_NotCompleted(t *testing.T) {
    repo := &MockPaymentRepository{
        payment: &domain.Payment{Status: domain.StatusPending},
    }
    svc := application.NewPaymentService(repo, nil, nil, zap.NewNop())
    h := NewPaymentHandler(svc, zap.NewNop())

    req := httptest.NewRequest("POST", "/api/v1/payments/"+testUUID+"/refund", nil)
    w := httptest.NewRecorder()
    // ... set up Gin context
    h.RefundPayment(c)

    assert.Equal(t, 422, w.Code)
    var body contract.ProblemDetail
    json.Unmarshal(w.Body.Bytes(), &body)
    assert.Equal(t, "state-transition-error", body.Title)
}
```

---

## Coding Conventions

### Python (Auth Service)

| Rule | How enforced |
|------|-------------|
| Formatting | `ruff format` (Black-compatible, 88-char lines) |
| Linting | `ruff check` (replaces flake8 + isort) |
| Type checking | `mypy --strict` — all functions must be typed |
| Naming | `snake_case` for functions/vars, `PascalCase` for classes |
| Async | All DB and Redis calls must be `async/await`; never `asyncio.run()` inside a handler |
| Error handling | Raise domain exceptions from application layer; map to HTTP in interface layer |
| Money | Always `decimal.Decimal`, never `float` |
| Secrets | Never in code or string literals; always from `settings.*` |

```python
# ✓ Correct
async def create_payment(self, amount: str, currency: str) -> PaymentResponse:
    decimal_amount = Decimal(amount)  # explicit conversion

# ✗ Wrong
def create_payment(self, amount, currency):  # no types
    float_amount = float(amount)             # float for money is forbidden
```

### Go (Payment Service)

| Rule | How enforced |
|------|-------------|
| Formatting | `gofmt` / `goimports` (auto-run by IDE) |
| Linting | `golangci-lint` with `.golangci.yaml` (14 linters) |
| Error handling | Every error must be handled or explicitly ignored with `//nolint:errcheck` comment |
| Naming | `camelCase` for unexported, `PascalCase` for exported |
| Context | First argument is always `ctx context.Context` for I/O-bound functions |
| Money | Always `shopspring/decimal.Decimal`, never `float64` |
| Comments | All exported symbols need a doc comment starting with the symbol name |

```go
// ✓ Correct
func (s *PaymentService) CreatePayment(ctx context.Context, cmd CreatePaymentCommand) (*domain.Payment, error) {
    amount, err := domain.NewMoney(cmd.Amount, cmd.Currency)
    if err != nil {
        return nil, fmt.Errorf("invalid amount: %w", err)  // always wrap errors
    }
    // ...
}

// ✗ Wrong
func (s *PaymentService) CreatePayment(cmd CreatePaymentCommand) *domain.Payment {
    amount, _ := domain.NewMoney(cmd.Amount, cmd.Currency)  // ignored error
    // ...
}
```

### Git commit messages (Conventional Commits)

The release workflow uses commit messages to determine version bumps:

```
feat: add bank_transfer payment method        → minor version bump (1.x.0)
fix: correct idempotency key validation       → patch version bump (1.0.x)
feat!: require customer_id on all payments    → major version bump (x.0.0)
chore: update golangci-lint to v1.60          → no release
docs: add scalability guide                   → no release
ci: add k6 integration test to pipeline       → no release
```

Format: `<type>(<optional scope>): <description>`

```bash
# Examples
git commit -m "feat(auth): add account suspension endpoint"
git commit -m "fix(payment): handle idempotency key case-insensitively"
git commit -m "feat!: require idempotency_key on all payment requests"
```

---

## PR Workflow

### Before opening a PR

```bash
# 1. Sync with main
git fetch origin
git rebase origin/main

# 2. Run all checks locally (same as CI)
# Python
cd services/auth-service
ruff check app/ --fix
ruff format app/
mypy app/ --strict --ignore-missing-imports
pytest tests/ --cov=app --cov-fail-under=80

# Go
cd services/payment-service
go vet ./...
golangci-lint run --config ../../.golangci.yaml
go test -race ./... -coverprofile=coverage.out
go tool cover -func=coverage.out | grep total  # must be ≥ 80%

# 3. Push to feature branch
git push origin feat/your-feature-name
```

### PR checklist

```
Before requesting review:
  [ ] Tests pass locally (coverage ≥ 80%)
  [ ] No new linting errors
  [ ] Commit messages follow Conventional Commits format
  [ ] API changes are reflected in docs/api-reference.md
  [ ] New environment variables are in .env.example and deployment-guide.md
  [ ] No secrets or credentials in code or commits
  [ ] If adding a Kafka message: wire contract updated in both Go and Python

Review SLA:
  - You will receive a review within 1 business day
  - Blocking feedback must be addressed before merge
  - 1 approval required (2 for production infrastructure changes)
```

### Merging

- **Squash merge** for feature/fix branches (keeps main history clean)
- **Merge commit** for release branches and hotfixes
- Delete the branch after merging

---

## Debugging Tips

### Reading structured logs

Both services emit JSON logs. Parse them with `jq`:

```bash
# Follow auth-service logs, pretty-print
docker compose logs -f auth-service | jq .

# Filter for errors only
docker compose logs auth-service | jq 'select(.level == "error")'

# Find all logs for a specific payment
docker compose logs payment-service | jq 'select(.payment_id == "pay_abc123")'

# Find all logs for a trace
docker compose logs -f | jq 'select(.trace_id == "abc123def456")'
```

### Tracing a request end-to-end

Every request carries a `traceparent` header (W3C TraceContext). Use Jaeger to see the full trace:

1. Open http://localhost:16686
2. Search by `trace_id` from the response `X-Request-ID` header  
   *(Note: request_id and trace_id are different — request_id is UUID v4, trace_id is OTel hex)*
3. Or search by `service: auth-service` and find your request by time

### Connecting to the databases

```bash
# Auth database
docker compose exec auth-postgres psql -U auth_user -d auth_db

# Payment database
docker compose exec payment-postgres psql -U pay_user -d payment_db

# Useful queries
SELECT id, email, role, failed_login_attempts, locked_until FROM users;
SELECT id, status, amount, currency, idempotency_key FROM payments ORDER BY created_at DESC LIMIT 10;

# Check audit log
SELECT * FROM payment_audit_log ORDER BY changed_at DESC LIMIT 20;
```

### Redis inspection

```bash
# Connect
docker compose exec redis redis-cli

# Check blacklisted tokens
SCAN 0 MATCH "blacklist:*" COUNT 100

# Check refresh tokens
SCAN 0 MATCH "refresh:*" COUNT 100

# Check login failure counters
SCAN 0 MATCH "lockout:*" COUNT 100
```

### Common error messages

| Error | Meaning | Fix |
|-------|---------|-----|
| `jwt_secret_key must be at least 32 characters` | `.env` JWT key too short | Regenerate: `python3 -c "import secrets; print(secrets.token_hex(32))"` |
| `connection refused :5432` | Postgres not ready | `docker compose --profile infra up -d && sleep 10` |
| `failed to connect to postgres` | Payment service DB unreachable | Check `DATABASE_URL` env var |
| `duplicate key value violates unique constraint` | Idempotency key reused with different params | Use a new `idempotency_key` |
| `only completed payments can be refunded` | Wrong state transition | Payment must be `completed` before refund |

---

## Common Mistakes

### 1. Using `float` for money

```python
# ✗ NEVER do this — 0.1 + 0.2 = 0.30000000000000004
amount = float("99.99")

# ✓ Always use Decimal
from decimal import Decimal
amount = Decimal("99.99")
```

### 2. Skipping the idempotency key on retries

If a network timeout occurs, **retry with the same idempotency key**. Using a different key on retry creates a duplicate payment:

```python
# ✗ Wrong — new key on retry creates duplicate charge
key = f"order-{order_id}-{int(time.time())}"

# ✓ Correct — deterministic key derived from business entity
key = f"order-{order_id}-v1"
```

### 3. Importing infrastructure into domain

```python
# ✗ Wrong — domain imports sqlalchemy (violates dependency rule)
from sqlalchemy.orm import Session

class User:
    def save(self, session: Session): ...

# ✓ Correct — domain defines interface; infrastructure implements it
class IUserRepository(ABC):
    @abstractmethod
    async def save(self, user: User) -> None: ...
```

### 4. Blocking async code

```python
# ✗ Wrong — blocks the event loop for all concurrent requests
import time
time.sleep(1)

# ✓ Correct
import asyncio
await asyncio.sleep(1)
```

### 5. Not checking errors in Go

```go
// ✗ Wrong — golangci-lint errcheck will catch this
payment, _ := s.repo.FindByID(ctx, id)

// ✓ Correct
payment, err := s.repo.FindByID(ctx, id)
if err != nil {
    return nil, fmt.Errorf("finding payment %s: %w", id, err)
}
```
