# Payment Platform

Enterprise-grade cloud-native payment processing system built with **Go** and **Python**, following Clean Architecture, Domain-Driven Design, and SOLID principles.

## Contents

- [Architecture Overview](#architecture-overview)
- [Service Boundaries](#service-boundaries)
- [Quick Start (Local)](#quick-start-local)
- [Kubernetes Deployment](#kubernetes-deployment)
- [Documentation Index](#documentation-index)
- [Technology Decisions](#technology-decisions)

---

## Architecture Overview

```
                            ┌─────────────────────────────────────────┐
  Client (Browser / Mobile) │          API Gateway (Kong)              │
  ─────────────────────────►│  TLS · Rate Limit · Routing · JWT Verify │
                            └──────────────┬──────────────┬────────────┘
                                           │              │
                               ┌───────────▼──┐  ┌────────▼──────────┐
                               │ Auth Service  │  │  Payment Service  │
                               │  Python 3.12  │  │     Go 1.23       │
                               │  FastAPI      │  │     Gin           │
                               │  Port: 8000   │  │     Port: 8080    │
                               └──────┬────────┘  └────────┬──────────┘
                                      │                     │
                               ┌──────▼──────┐    ┌────────▼──────────┐
                               │ PostgreSQL   │    │   PostgreSQL       │
                               │  auth_db     │    │   payment_db       │
                               └─────────────┘    └────────┬──────────┘
                                      │                     │ Kafka Event
                               ┌──────▼──────┐    ┌────────▼──────────┐
                               │    Redis     │    │  Notification Svc  │
                               │ Token store  │    │     Go Kafka       │
                               └─────────────┘    └───────────────────┘

  ─────────────── Observability ────────────────────────────────────────

  Services → OTel Collector → Jaeger (traces)
  Services → /metrics ←── Prometheus ──► Alertmanager ──► PagerDuty / Slack
  Pods stdout ──► Promtail ──► Loki ◄── Grafana (dashboards)
  cert-manager ──► Let's Encrypt ──► TLS Secrets ──► Ingress
```

**Design principles applied throughout:**
- **Clean Architecture** — domain layer has zero external imports; dependencies point inward only
- **DDD** — each service is a bounded context with its own aggregate roots, value objects, and repository interfaces
- **12-Factor** — config from environment, stateless processes, disposable containers
- **Zero-trust networking** — default-deny `NetworkPolicy`; services whitelist their own consumers

---

## Service Boundaries

| Service | Language | Port | Responsibility |
|---------|----------|------|----------------|
| **Auth Service** | Python 3.12 / FastAPI | 8000 | JWT issuance, RBAC, OAuth2 `client_credentials`, user lockout |
| **Payment Service** | Go 1.23 / Gin | 8080 | Payment state machine, idempotency, Kafka event publishing |
| **Kong API Gateway** | — | 80/443 | TLS termination, rate limiting (50 rps/200 rpm), routing |
| **OTel Collector** | — | 4317/4318 | Span buffering, tail sampling, Jaeger fan-out |
| **Prometheus** | — | 9090 | Metrics scraping, SLO evaluation, alert firing |
| **Loki** | — | 3100 | Structured log storage (30-day retention) |
| **Grafana** | — | 3000 | Metrics + logs + traces dashboards |

### Payment State Machine

```
  [pending] ──Process()──► [processing] ──Complete()──► [completed] ──Refund()──► [refunded]
      │                         │
      └──────Fail()─────────────┴──────────────────────────────────────► [failed]
```

All transitions enforced in `domain/payment.go` — the state machine cannot be bypassed by the application or infrastructure layer.

---

## Quick Start (Local)

### Prerequisites

- Docker Desktop ≥ 4.25
- `docker compose` plugin
- `make` (optional, for shortcuts)

### 1 — Clone and configure

```bash
git clone https://github.com/your-org/payment-platform.git
cd payment-platform
cp .env.example .env
```

Edit `.env` — **the only required change** before first run is generating a JWT secret:

```bash
# Generate a secure 64-character hex JWT secret
python3 -c "import secrets; print(secrets.token_hex(32))"
# Paste the output into JWT_SECRET_KEY in .env
```

### 2 — Start infrastructure only

```bash
# Databases + Redis + Kafka (no application services)
docker compose --profile infra up -d

# Wait for postgres to be healthy
docker compose ps
```

### 3 — Run database migrations

```bash
cd services/auth-service
alembic upgrade head
```

### 4 — Start all services

```bash
# From project root
docker compose --profile full up -d

# Tail logs
docker compose logs -f auth-service payment-service
```

### 5 — Verify

```bash
# Auth service health
curl http://localhost:8000/health/ready

# Payment service health
curl http://localhost:8080/health/ready

# OpenAPI docs
open http://localhost:8000/docs        # Auth Service
open http://localhost:3000             # Grafana (admin / change_me_grafana)
```

### Docker Compose Profiles

| Profile | Services started |
|---------|-----------------|
| `infra` | postgres (auth + payment), redis, kafka, zookeeper |
| `obs` | prometheus, grafana, loki, promtail, jaeger |
| `tools` | pgadmin, redis-commander |
| `full` | everything above + auth-service + payment-service |

```bash
docker compose --profile infra --profile obs up -d   # infra + observability only
```

---

## Kubernetes Deployment

See [`docs/deployment-guide.md`](docs/deployment-guide.md) for full instructions. Quick reference:

```bash
# Install Prometheus Operator (prerequisite)
helm install prometheus-operator prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace

# Install cert-manager (prerequisite)
helm install cert-manager jetstack/cert-manager \
  --namespace cert-manager --create-namespace --set installCRDs=true

# Deploy (staging)
./scripts/k8s-apply.sh staging

# Deploy (production) — requires manual approval in GitHub Environments
./scripts/k8s-apply.sh production
```

---

## Documentation Index

| Document | Description |
|----------|-------------|
| [`docs/architecture.md`](docs/architecture.md) | Clean Architecture layers, DDD bounded contexts, SOLID patterns used |
| [`docs/api-reference.md`](docs/api-reference.md) | All endpoints, request/response schemas, error codes, examples |
| [`docs/deployment-guide.md`](docs/deployment-guide.md) | Local dev, staging, production, rollback, secrets management |
| [`docs/security.md`](docs/security.md) | Auth flows, JWT lifecycle, RBAC permissions, secrets, network policy |
| [`docs/scalability.md`](docs/scalability.md) | HPA configuration, load testing, capacity planning, bottlenecks |
| [`docs/onboarding.md`](docs/onboarding.md) | Developer setup, coding conventions, PR workflow, testing guide |
| [`docs/runbooks/`](docs/runbooks/) | Alert-by-alert troubleshooting guides for on-call engineers |

---

## Technology Decisions

| Decision | Alternative considered | Why chosen |
|----------|----------------------|------------|
| Go for Payment Service | Node.js, Rust | Predictable latency, native goroutines for concurrent payment processing, static binary |
| Python for Auth Service | Go, Node.js | Rich JWT/bcrypt/OAuth2 ecosystem, async FastAPI, Pydantic validation, developer ergonomics |
| PostgreSQL (not MongoDB) | MongoDB, CockroachDB | ACID transactions required for financial data; `NUMERIC(19,4)` for amounts; row-level audit triggers |
| Redis for token blacklist | DB blacklist, short TTL only | O(1) lookup; sub-millisecond revocation; TTL auto-expiry aligns with token expiry |
| Kafka (not RabbitMQ) | RabbitMQ, SQS | Durable log replay; consumer groups for notification service; exactly-once with idempotent producer |
| Kustomize (not Helm for deploy) | Helm upgrade | Git-tracked overlays; `kustomize edit set image` for exact SHA pinning; no Helm state drift |
| Cosign keyless signing | Long-lived signing key | GitHub OIDC; no key rotation; Sigstore transparency log as tamper evidence |
| Multi-window SLO burn rate alerts | Simple threshold alerts | Eliminates false positives from deploys/GC pauses; error budget is the right proxy for user impact |
