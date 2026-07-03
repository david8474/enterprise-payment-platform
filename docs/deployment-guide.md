# Deployment Guide

## Contents

1. [Local Development](#local-development)
2. [Prerequisites for Kubernetes](#prerequisites-for-kubernetes)
3. [Staging Deployment](#staging-deployment)
4. [Production Deployment](#production-deployment)
5. [Secrets Management](#secrets-management)
6. [Rolling Back](#rolling-back)
7. [Database Migrations](#database-migrations)
8. [Environment Reference](#environment-reference)

---

## Local Development

### First-time setup

```bash
# 1. Clone
git clone https://github.com/your-org/payment-platform.git
cd payment-platform

# 2. Copy and edit environment file
cp .env.example .env

# 3. Generate JWT secret (required — service won't start without it)
python3 -c "import secrets; print(secrets.token_hex(32))"
# Edit .env: JWT_SECRET_KEY=<output from above>

# 4. Start infrastructure (postgres, redis, kafka)
docker compose --profile infra up -d

# 5. Run auth-service migrations
cd services/auth-service
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
cd ../..

# 6. Start all services + observability
docker compose --profile full --profile obs up -d
```

### Iterating on Auth Service (Python)

```bash
cd services/auth-service

# Install deps (once)
pip install -r requirements.txt -r requirements-dev.txt

# Run with hot reload (talks to Docker infra)
DATABASE_URL=postgresql+asyncpg://auth_user:change_me_auth_db@localhost:5432/auth_db \
REDIS_URL=redis://localhost:6379/0 \
JWT_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))") \
uvicorn app.main:app --reload --port 8000

# Run tests
pytest tests/ -v --cov=app --cov-fail-under=80
```

### Iterating on Payment Service (Go)

```bash
cd services/payment-service

# Run with live reload (requires Air: go install github.com/air-verse/air@latest)
DATABASE_URL=postgres://pay_user:change_me_pay_db@localhost:5432/payment_db \
JWT_SECRET_KEY=your-jwt-secret \
air

# Or run directly
go run ./cmd/server/...

# Run tests
go test -race ./... -v

# Run linter
golangci-lint run --config ../../.golangci.yaml
```

### Useful local URLs

| Service | URL | Credentials |
|---------|-----|-------------|
| Auth Service API | http://localhost:8000/docs | — |
| Payment Service API | http://localhost:8080 | — |
| Grafana | http://localhost:3000 | admin / `GRAFANA_PASSWORD` in `.env` |
| pgAdmin | http://localhost:5050 | `PGADMIN_EMAIL` / `PGADMIN_PASSWORD` in `.env` |
| Jaeger UI | http://localhost:16686 | — |
| Prometheus | http://localhost:9090 | — |
| Kong Admin | http://localhost:8001 | — |

---

## Prerequisites for Kubernetes

Install these tools once per workstation:

```bash
# kubectl
curl -LO "https://dl.k8s.io/release/v1.30.0/bin/linux/amd64/kubectl"
sudo install kubectl /usr/local/bin/

# Kustomize
curl -s "https://raw.githubusercontent.com/kubernetes-sigs/kustomize/master/hack/install_kustomize.sh" | bash
sudo mv kustomize /usr/local/bin/

# Helm (for prerequisites only — platform deploys via Kustomize)
curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash

# cosign (image verification)
brew install cosign   # macOS
```

### Install cluster prerequisites (once per cluster)

```bash
# Prometheus Operator (installs CRDs for ServiceMonitor, PrometheusRule)
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm install prometheus-operator prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --create-namespace \
  --set grafana.enabled=false \
  --set alertmanager.enabled=true

# cert-manager (installs CRDs for Certificate, ClusterIssuer)
helm repo add jetstack https://charts.jetstack.io
helm repo update
helm install cert-manager jetstack/cert-manager \
  --namespace cert-manager \
  --create-namespace \
  --set installCRDs=true

# Vault Agent Injector (for secret injection into pods)
helm repo add hashicorp https://helm.releases.hashicorp.com
helm install vault hashicorp/vault \
  --namespace vault \
  --create-namespace \
  --set "injector.enabled=true"
```

---

## Staging Deployment

Staging deploys happen automatically from the `develop` branch via GitHub Actions. For manual deployment:

```bash
# 1. Set kubeconfig
export KUBECONFIG=~/.kube/staging.yaml

# 2. Verify cluster access
kubectl get nodes

# 3. Deploy using the convenience script
# (applies: namespace → RBAC → configmaps → databases → wait → apps → networking → observability)
./scripts/k8s-apply.sh staging sha-<COMMIT_SHA>

# 4. Monitor rollout
kubectl rollout status deployment/auth-service -n payments --timeout=300s
kubectl rollout status deployment/payment-service -n payments --timeout=300s

# 5. Smoke test
curl -sf https://staging.payments.example.com/auth/health/ready
curl -sf https://staging.payments.example.com/payments/health/ready
```

### Verify the deployed image

Every production image is signed with cosign. Verify before trusting:

```bash
cosign verify \
  ghcr.io/your-org/payment-platform/auth-service:sha-abc1234 \
  --certificate-identity-regexp="https://github.com/your-org/payment-platform" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com"
```

---

## Production Deployment

**Production deployment requires manual approval** in GitHub Environments. The process:

1. Merge PR to `main`
2. CI/CD pipeline runs: lint → test → build → sign → deploy staging → k6 smoke test
3. GitHub Actions pauses at the `deploy-production` job and posts an approval request
4. A required reviewer approves in GitHub → deployment proceeds
5. Kustomize applies with the exact SHA tag

### Manual production deployment (emergency)

Only for situations where the CI/CD pipeline is unavailable:

```bash
# 1. Set production kubeconfig
export KUBECONFIG=~/.kube/production.yaml

# 2. Pin the image SHA in the production overlay
cd infrastructure/k8s/overlays/production
kustomize edit set image \
  ghcr.io/payment-platform/auth-service=ghcr.io/your-org/payment-platform/auth-service:sha-<SHA>
kustomize edit set image \
  ghcr.io/payment-platform/payment-service=ghcr.io/your-org/payment-platform/payment-service:sha-<SHA>

# 3. Dry-run first
kubectl apply -k . --dry-run=server

# 4. Apply
kubectl apply -k . --server-side --force-conflicts

# 5. Monitor both deployments
kubectl rollout status deployment/auth-service -n payments --timeout=600s
kubectl rollout status deployment/payment-service -n payments --timeout=600s

# 6. Verify Prometheus is seeing traffic
kubectl port-forward svc/prometheus 9090 -n monitoring &
curl 'http://localhost:9090/api/v1/query?query=rate(payment_created_total[2m])'
```

---

## Secrets Management

### Development (Docker Compose)

Secrets are in `.env` (gitignored). See `.env.example` for required keys.

```bash
# Generate JWT secret
python3 -c "import secrets; print(secrets.token_hex(32))"

# Generate internal service token
openssl rand -hex 32
```

### Kubernetes (Staging / Production)

Secrets are managed by **HashiCorp Vault** with the Vault Agent Injector. The platform **never stores real secrets in Kubernetes Secrets directly**; they are injected at pod startup.

**How it works:**
1. `infrastructure/secrets/vault-policy.hcl` defines least-privilege policies per service
2. `infrastructure/secrets/external-secrets.yaml` defines the ExternalSecret CRDs that sync Vault paths to K8s secrets
3. The Vault Agent sidecar annotates on pod specs inject secrets as files into `/vault/secrets/`
4. Services read secrets from mounted files or environment variables

**Required Vault paths:**
```
secret/payment-platform/auth-service/
  jwt_secret_key        (min 32 chars hex)
  database_url          (full postgres DSN)
  redis_url             (full redis URI)
  internal_service_token

secret/payment-platform/payment-service/
  database_url
  jwt_secret_key        (same value as auth-service)
  kafka_brokers

secret/payment-platform/alertmanager/
  slack_webhook_url
  pagerduty_payments_key
  pagerduty_platform_key
```

**Rotating a secret:**
```bash
# 1. Update in Vault
vault kv put secret/payment-platform/auth-service jwt_secret_key=<new-value>

# 2. Restart the auth-service pods to pick up the new mount
kubectl rollout restart deployment/auth-service -n payments

# 3. After restart, invalidate all existing tokens (they used the old key)
# All active users will need to re-login on their next request
```

---

## Rolling Back

### Kubernetes rollback (fastest)

```bash
# Roll back to the previous deployment revision
kubectl rollout undo deployment/auth-service -n payments
kubectl rollout undo deployment/payment-service -n payments

# Check rollout history
kubectl rollout history deployment/auth-service -n payments
kubectl rollout history deployment/payment-service -n payments

# Roll back to a specific revision
kubectl rollout undo deployment/auth-service --to-revision=3 -n payments
```

### Kustomize rollback (preferred — keeps Git as source of truth)

```bash
# 1. Find the last known good SHA
git log --oneline services/payment-service/

# 2. Update the production overlay to the previous SHA
cd infrastructure/k8s/overlays/production
kustomize edit set image \
  ghcr.io/payment-platform/payment-service=ghcr.io/your-org/payment-platform/payment-service:sha-<GOOD_SHA>

# 3. Commit and push (triggers CI)
git add kustomization.yaml
git commit -m "revert(deploy): rollback payment-service to sha-<GOOD_SHA>"
git push
```

---

## Database Migrations

### Auth Service (Alembic)

```bash
cd services/auth-service

# Apply all pending migrations
DATABASE_URL=postgresql+asyncpg://auth_user:pass@host:5432/auth_db \
alembic upgrade head

# Check current revision
alembic current

# Generate a new migration
alembic revision --autogenerate -m "add_payment_method_to_users"

# Roll back one step
alembic downgrade -1
```

Migrations run automatically on pod startup via `docker-entrypoint.sh`. The `startupProbe` gives up to 90 seconds for migrations to complete before marking the pod ready.

### Payment Service (Raw SQL)

Payment migrations are plain SQL files in `infrastructure/db/migrations/payment/`. Apply in order:

```bash
psql "postgresql://pay_user:pass@host:5432/payment_db" \
  -f infrastructure/db/migrations/payment/001_create_payments.sql
```

---

## Environment Reference

### Auth Service environment variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | ✓ | — | PostgreSQL DSN: `postgresql+asyncpg://user:pass@host:5432/auth_db` |
| `REDIS_URL` | ✓ | — | Redis URI: `redis://[:password@]host:6379/0` |
| `JWT_SECRET_KEY` | ✓ | — | HMAC secret, min 32 chars. Must match payment-service |
| `JWT_ALGORITHM` | — | `HS256` | JWT signing algorithm |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | — | `15` | Access token TTL |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | — | `7` | Refresh token TTL |
| `PAYMENT_SERVICE_URL` | — | `http://payment-service:8080` | Payment service base URL |
| `INTERNAL_SERVICE_TOKEN` | — | `""` | Token for internal service calls |
| `ENVIRONMENT` | — | `production` | `production` \| `staging` \| `development` |
| `DEBUG` | — | `false` | Enables debug logging, reloader |
| `LOG_LEVEL` | — | `INFO` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | — | `http://jaeger:4317` | OTel Collector / Jaeger endpoint |

### Payment Service environment variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | ✓ | — | PostgreSQL DSN: `postgres://user:pass@host:5432/payment_db` |
| `JWT_SECRET_KEY` | ✓ | — | Same HMAC secret as auth-service (validates inter-service JWTs) |
| `KAFKA_BROKERS` | — | `kafka:9092` | Comma-separated Kafka broker list |
| `KAFKA_TOPIC` | — | `payment-events` | Topic for payment domain events |
| `PORT` | — | `8080` | HTTP listen port |
| `SERVICE_NAME` | — | `payment-service` | OTel service name |
| `SERVICE_VERSION` | — | `1.0.0` | OTel service version |
| `ENVIRONMENT` | — | `production` | Deployment environment label |
| `DEBUG` | — | `false` | Enables Gin debug mode |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | — | `jaeger:4318` | OTel Collector OTLP HTTP endpoint |
