# Security Guide

## Contents

1. [Authentication Architecture](#authentication-architecture)
2. [JWT Token Lifecycle](#jwt-token-lifecycle)
3. [RBAC Permission Model](#rbac-permission-model)
4. [OAuth2 Machine-to-Machine Flow](#oauth2-machine-to-machine-flow)
5. [Secrets Management](#secrets-management)
6. [Network Security](#network-security)
7. [Container Security](#container-security)
8. [Database Security](#database-security)
9. [Security Headers](#security-headers)
10. [Threat Model](#threat-model)
11. [Security Checklist (Pre-Production)](#security-checklist)

---

## Authentication Architecture

```
Client
  │
  ▼  POST /auth/login  (email + password)
Auth Service
  │  1. Find user by email (PostgreSQL)
  │  2. Verify bcrypt hash (rounds=12)
  │  3. Check lockout (failed_login_attempts ≥ 5)
  │  4. Issue JWT pair (HS256, HMAC secret from Vault)
  │  5. Store refresh token jti in Redis (TTL = 7 days)
  ▼
Client receives: access_token (15 min) + refresh_token (7 days)

Client
  │
  ▼  POST /gateway/payments  (Authorization: Bearer <access_token>)
Kong Gateway
  │  1. Validate JWT signature (shared HMAC key)
  │  2. Check expiry, `nbf`, `iss` claims
  │  3. Rate-limit by `sub` claim (merchant ID)
  ▼
Auth Service /gateway/payments
  │  1. Extract claims (sub, role) from JWT — no DB lookup
  │  2. RBACPolicy.check(role, permission.PAYMENT_CREATE)
  │  3. HttpPaymentGateway.create_payment(...)
  │     → inject X-Merchant-ID, X-Request-ID, traceparent
  ▼
Payment Service /api/v1/payments
  │  1. InterServiceAuth middleware validates JWT locally
  │  2. No round-trip to Auth Service (HMAC validation is local)
  │  3. Reads X-Merchant-ID header (trusted — set by Auth)
  ▼
  Process payment, persist, publish Kafka event
```

### Why HMAC (HS256) over RSA (RS256)?

For this architecture, HS256 is appropriate because:
- There is only **one verifier** (the Payment Service), so the asymmetric advantage of RS256 (public key distribution) does not apply
- The secret is stored in Vault and rotated; compromise radius is limited
- HS256 is ~10× faster than RS256 signature verification under load

If the payment service were to become a public API consumed by external third parties, **RS256 should be adopted** so the public key can be published via JWKS without exposing the signing key.

---

## JWT Token Lifecycle

```
┌─────────────────────────────────────────────────────────────────────┐
│  ACCESS TOKEN (15 min TTL)                                          │
│  ─────────────────────────                                          │
│  • Used for every API call                                          │
│  • Validated by signature check only (no Redis lookup)              │
│  • Revocation on logout: jti written to Redis blacklist             │
│  • If Redis is down: tokens remain valid until natural expiry       │
│    (15-min window) — acceptable risk for operational resilience     │
└─────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────┐
│  REFRESH TOKEN (7 day TTL)                                          │
│  ─────────────────────────                                          │
│  • Single-use: using it blacklists the old token and issues new     │
│  • Redis stores: refresh:<jti> → user_id (TTL = 7 days)            │
│  • If a reused refresh token is detected:                           │
│    → Both old and new tokens invalidated (token theft indicator)    │
│  • On logout: refresh token jti deleted from Redis immediately      │
└─────────────────────────────────────────────────────────────────────┘
```

### Token Revocation

The platform uses the **blacklist pattern** (not expiry-only):

```
POST /auth/logout
  → redis.setex("blacklist:<jti>", remaining_ttl, "1")
  → redis.delete("refresh:<jti>")

On every authenticated request:
  → redis.exists("blacklist:<jti>")  ← O(1) Redis lookup
  → if exists → return 401 immediately
```

**Redis unavailability impact:** If Redis goes down, logout does not take immediate effect. Tokens remain valid until their 15-minute natural expiry. This is a deliberate trade-off prioritising availability over instant revocation. The `RedisDown` alert fires within 1 minute; the maximum exposure window is 15 minutes.

---

## RBAC Permission Model

Four roles with hierarchical permissions:

| Permission | ADMIN | MERCHANT | CUSTOMER | SUPPORT |
|-----------|-------|----------|----------|---------|
| `payment:create` | ✓ | ✓ | — | — |
| `payment:read:own` | ✓ | ✓ | ✓ | ✓ |
| `payment:read:all` | ✓ | — | — | ✓ |
| `payment:refund` | ✓ | ✓ | — | — |
| `payment:complete` | ✓ | — | — | — |
| `user:read` | ✓ | — | — | ✓ |
| `user:write` | ✓ | — | — | — |
| `user:delete` | ✓ | — | — | — |
| `oauth2:manage` | ✓ | ✓ | — | — |
| `audit:read` | ✓ | — | — | ✓ |

### How RBAC is enforced

```python
# app/domain/policies/rbac.py — domain layer, no infrastructure
class RBACPolicy:
    _ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
        UserRole.ADMIN: frozenset(Permission),   # all permissions
        UserRole.MERCHANT: frozenset({
            Permission.PAYMENT_CREATE,
            Permission.PAYMENT_READ_OWN,
            Permission.PAYMENT_REFUND,
            Permission.OAUTH2_MANAGE,
        }),
        ...
    }

    @classmethod
    def check(cls, role: UserRole, permission: Permission) -> None:
        if permission not in cls._ROLE_PERMISSIONS.get(role, frozenset()):
            raise PermissionDeniedError(f"Role {role} lacks {permission}")
```

The RBAC check happens in the **application layer** before any call to the Payment Service. A permission denied error never reaches the infrastructure layer.

---

## OAuth2 Machine-to-Machine Flow

For server-to-server integrations (no user present):

```
1. Developer registers a client:
   POST /api/v1/oauth2/clients
   { "name": "my-app", "allowed_scopes": ["payment:create"] }
   ← { "client_id": "cl_...", "client_secret": "cs_..." }  ← shown ONCE

2. App requests an M2M token (every hour, before expiry):
   POST /api/v1/oauth2/token
   Content-Type: application/x-www-form-urlencoded
   grant_type=client_credentials&client_id=cl_...&client_secret=cs_...&scope=payment:create
   ← { "access_token": "...", "expires_in": 3600 }

3. App uses the token exactly like a user token:
   POST /api/v1/gateway/payments
   Authorization: Bearer <M2M access_token>
```

**Client secret storage:** The `client_secret` is stored as a bcrypt hash in the database (same as passwords). There is no way to retrieve it after registration. If lost, revoke the client and create a new one.

---

## Secrets Management

### What is a secret?

| Secret | Rotation period | Storage |
|--------|----------------|---------|
| JWT signing key | 90 days | Vault dynamic secret |
| Internal service token | 30 days | Vault dynamic secret |
| PostgreSQL passwords | 30 days | Vault dynamic secret |
| Redis password | 90 days | Vault static secret |
| TLS certificates | 60 days (auto) | cert-manager / K8s Secret |
| PagerDuty API key | Annual | Vault static secret |
| OAuth2 client secrets | On compromise | Database (bcrypt hashed) |

### What is NOT a secret

- Service URLs (`http://payment-service:8080`) — ConfigMap
- Log levels, timeouts, feature flags — ConfigMap
- JWT algorithm (`HS256`) — ConfigMap
- Database name (`payment_db`) — ConfigMap

### Secret injection (Kubernetes)

Secrets flow: **Vault → Vault Agent sidecar → Pod filesystem → Service env var**

```yaml
# Pod annotation triggers Vault Agent injection
vault.hashicorp.com/agent-inject: "true"
vault.hashicorp.com/role: "auth-service"
vault.hashicorp.com/agent-inject-secret-jwt: "secret/payment-platform/auth-service"
vault.hashicorp.com/agent-inject-template-jwt: |
  {{- with secret "secret/payment-platform/auth-service" -}}
  export JWT_SECRET_KEY="{{ .Data.data.jwt_secret_key }}"
  {{- end }}
```

The service reads the env var; the actual secret never appears in any ConfigMap or Kubernetes Secret YAML.

### Detecting secret leakage

- GitHub secret scanning is enabled (blocks commits containing patterns matching API keys / JWTs)
- Trivy filesystem scan in CI checks `requirements.txt` and source for hardcoded secrets
- Dependabot automatically PRs security patches for vulnerable library versions

---

## Network Security

### Zero-Trust NetworkPolicy

All inter-pod traffic is denied by default. Services must explicitly whitelist their consumers.

```yaml
# Default deny all
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: default-deny-all, namespace: payments }
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
```

Explicit allow rules (from `network-policies.yaml`):

| Source | Destination | Port | Purpose |
|--------|-------------|------|---------|
| Kong | auth-service | 8000 | Route `/auth/*` |
| Kong | payment-service | 8080 | Route `/payments/*` (not direct; via Auth) |
| auth-service | payment-service | 8080 | Gateway proxy |
| auth-service | auth-postgres | 5432 | Database |
| auth-service | redis | 6379 | Token blacklist |
| payment-service | payment-postgres | 5432 | Database |
| payment-service | kafka | 9092 | Event publishing |
| prometheus | `*.payments` | 8000/8080 | Metrics scraping |
| All pods | DNS | 53 | Cluster DNS |

### TLS

All external traffic is TLS-terminated at the Kong Ingress. Internal cluster traffic is **not** TLS by default (relying on network policies and mTLS is a future hardening step). The Nginx Ingress enforces:
- HSTS: `max-age=31536000; includeSubDomains; preload`
- Minimum TLS 1.2 (TLS 1.3 preferred)
- HSTS preloaded in browsers

---

## Container Security

Every service container enforces:

```yaml
securityContext:
  runAsNonRoot: true
  runAsUser: 10001       # non-root UID
  runAsGroup: 10001
  readOnlyRootFilesystem: true   # no write to container filesystem
  allowPrivilegeEscalation: false
  capabilities:
    drop: [ALL]          # drop all Linux capabilities
  seccompProfile:
    type: RuntimeDefault # syscall filter
```

**Multi-stage Dockerfiles** ensure:
- Final image contains only the runtime binary (no build tools, no compiler, no package manager)
- Go payment service builds to a `scratch` base image (no OS)
- Python auth service uses `python:3.12-slim` with `pip` removed after install

**Image scanning** (two layers in CI):
1. Trivy filesystem scan on source **before** build (catches CVEs in `requirements.txt`, `go.sum`)
2. Trivy image scan on the final built image (catches OS package CVEs in the base image)

**Image signing** — every pushed image is signed with cosign using GitHub OIDC (keyless). The signature is stored in the Sigstore public transparency log. Deployment pipelines can verify signatures before pulling.

---

## Database Security

### PostgreSQL hardening

```sql
-- Each service has a dedicated DB user with minimal permissions
CREATE USER auth_service WITH PASSWORD '...';
GRANT CONNECT ON DATABASE auth_db TO auth_service;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO auth_service;
REVOKE CREATE ON SCHEMA public FROM auth_service;  -- cannot create tables

-- Audit trigger: every payment status change is logged immutably
CREATE OR REPLACE FUNCTION log_payment_status_change() RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status IS DISTINCT FROM NEW.status THEN
        INSERT INTO payment_audit_log(payment_id, old_status, new_status)
        VALUES (NEW.id, OLD.status, NEW.status);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
```

### SQL injection prevention

- All queries use **parameterised statements** via SQLAlchemy Core (Python) and `pgx` (Go)
- No raw string concatenation in any query
- `gosec G202` linter rule flags any SQL string concatenation in Go at lint time
- `bandit B608` flags any SQL string formatting in Python at lint time

### Amount storage

Financial amounts are stored as `NUMERIC(19,4)` — an exact decimal type. Never `FLOAT` or `DOUBLE`. The Go service uses `shopspring/decimal`; the Python service uses Python's built-in `decimal.Decimal`. Neither can represent `0.1 + 0.2 = 0.30000000000000004`.

---

## Security Headers

Returned by the Nginx Ingress on every response:

```
Strict-Transport-Security: max-age=31536000; includeSubDomains; preload
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: payment=(), camera=(), microphone=()
```

---

## Threat Model

| Threat | Mitigation |
|--------|-----------|
| Credential stuffing | 5-attempt lockout, Slack alert > 10 failures/sec, Kong rate limiting |
| JWT theft | Short 15-min TTL, immediate blacklist on logout via Redis |
| Double-charge on retry | Idempotency key (unique per attempt), DB `UNIQUE` constraint |
| Payment amount tampering | Amount as string decimal (client cannot inject float rounding), server-side validation |
| SSRF via payment gateway | HttpPaymentGateway uses explicit URL from config; no user-supplied URL |
| SQL injection | Parameterised queries only; gosec/bandit lint checks |
| Container escape | Read-only rootfs, no capabilities, seccomp RuntimeDefault, non-root UID |
| Secret leakage | Vault injection; no secrets in ConfigMaps; GitHub secret scanning |
| Supply chain attack | Cosign image signing; Trivy CVE scanning; Dependabot weekly updates |
| Replay attack | JWT `jti` claim; blacklist on use for refresh tokens |
| Man-in-the-middle | TLS everywhere externally; HSTS preload; cert-manager auto-renewal |

---

## Security Checklist

Run this checklist before every production deployment:

```
Pre-deployment:
  [ ] No secrets in ConfigMaps or code (grep -r "password\|secret\|token" k8s/ | grep -v "secretRef\|secretName")
  [ ] All images signed (cosign verify ghcr.io/your-org/...)
  [ ] Trivy scan shows no CRITICAL CVEs
  [ ] NetworkPolicy default-deny applied to payments namespace
  [ ] readOnlyRootFilesystem: true on all containers
  [ ] JWT_SECRET_KEY rotated in last 90 days (check Vault)

Post-deployment:
  [ ] Auth service health probe 200: curl /health/ready
  [ ] Payment service health probe 200: curl /health/ready
  [ ] Prometheus metric rate(payment_created_total[2m]) > 0
  [ ] Grafana SLO dashboard: burn rate < 1×
  [ ] Alertmanager: no active critical alerts
  [ ] Login test: POST /auth/login with test account
  [ ] Payment test: POST /gateway/payments with test idempotency key
```
