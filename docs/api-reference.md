# API Reference

All APIs follow [RFC 7807 Problem+JSON](https://www.rfc-editor.org/rfc/rfc7807) for error responses.

**Base URL (production):** `https://payments.example.com`  
**Base URL (staging):** `https://staging.payments.example.com`  
**Base URL (local):** `http://localhost:8000` (Auth), `http://localhost:8080` (Payment direct)

Interactive docs (local): `http://localhost:8000/docs`

## Contents

1. [Authentication](#authentication)
2. [Auth Service API](#auth-service-api)
   - [Register](#post-apiv1authregister)
   - [Login](#post-apiv1authlogin)
   - [Refresh Token](#post-apiv1authrefresh)
   - [Logout](#post-apiv1authlogout)
   - [Token Introspect](#get-apiv1authintrospect)
3. [OAuth2 API](#oauth2-api)
   - [Register Client](#post-apiv1oauth2clients)
   - [Token (client_credentials)](#post-apiv1oauth2token)
   - [List Clients](#get-apiv1oauth2clients)
   - [Revoke Client](#delete-apiv1oauth2clientsclient_id)
4. [Payment Gateway API](#payment-gateway-api)
   - [Create Payment](#post-apiv1gatewaypayments)
   - [Get Payment](#get-apiv1gatewaypaymentspayment_id)
   - [Refund Payment](#post-apiv1gatewaypaymentspayment_idrefund)
5. [Payment Service API (direct, internal)](#payment-service-api-direct-internal)
6. [Error Reference](#error-reference)
7. [Rate Limits](#rate-limits)

---

## Authentication

All protected endpoints require:
```
Authorization: Bearer <access_token>
```

**Token lifecycle:**
- Access tokens expire in **15 minutes**
- Refresh tokens expire in **7 days** and are **single-use** (rotation on every refresh)
- Logout immediately blacklists the token via Redis

---

## Auth Service API

### POST /api/v1/auth/register

Creates a new user account.

**Request**
```json
{
  "email": "merchant@example.com",
  "password": "SecurePass123!",
  "role": "merchant"
}
```

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `email` | string | ✓ | Valid email format |
| `password` | string | ✓ | Min 12 chars, 1 uppercase, 1 digit |
| `role` | string | — | `admin` \| `merchant` \| `customer` \| `support`. Default: `customer` |

**Response `201 Created`**
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "email": "merchant@example.com",
  "role": "merchant"
}
```

**Errors**

| Status | Code | Condition |
|--------|------|-----------|
| 409 | `conflict` | Email already registered |
| 422 | `validation_error` | Password too weak or invalid email |

---

### POST /api/v1/auth/login

Authenticates a user and returns JWT tokens.

**Request**
```json
{
  "email": "merchant@example.com",
  "password": "SecurePass123!"
}
```

**Response `200 OK`**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_at": "2024-01-15T12:15:00Z"
}
```

**JWT Access Token Claims**
```json
{
  "sub": "550e8400-e29b-41d4-a716-446655440000",
  "email": "merchant@example.com",
  "role": "merchant",
  "jti": "unique-token-id",
  "iat": 1705312200,
  "exp": 1705313100
}
```

**Errors**

| Status | Condition |
|--------|-----------|
| 401 | Invalid credentials |
| 423 | Account locked (5 failed attempts within 30 minutes) |
| 403 | Account suspended |

---

### POST /api/v1/auth/refresh

Exchanges a refresh token for a new token pair. **The refresh token is invalidated after use** (single-use rotation).

**Request**
```json
{
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response `200 OK`** — same shape as login response.

**Errors**

| Status | Condition |
|--------|-----------|
| 401 | Refresh token expired, already used, or blacklisted |

---

### POST /api/v1/auth/logout

Invalidates the current access token immediately. The token is written to the Redis blacklist with TTL equal to the token's remaining lifetime.

**Headers required:** `Authorization: Bearer <access_token>`

**Response `204 No Content`**

---

### GET /api/v1/auth/introspect

Validates and decodes the current token. Used by internal services to verify token claims.

**Headers required:** `Authorization: Bearer <access_token>`

**Response `200 OK`**
```json
{
  "sub": "550e8400-e29b-41d4-a716-446655440000",
  "email": "merchant@example.com",
  "role": "merchant",
  "active": true
}
```

**Errors**

| Status | Condition |
|--------|-----------|
| 401 | Token expired or blacklisted |

---

## OAuth2 API

Machine-to-machine authentication using RFC 6749 §4.4 client_credentials grant.

### POST /api/v1/oauth2/clients

Registers a new M2M OAuth2 client. **The `client_secret` is returned only once.** Store it securely.

**Headers required:** `Authorization: Bearer <access_token>` (user must be authenticated)

**Request**
```json
{
  "name": "Payment Integration App",
  "allowed_scopes": ["payment:create", "payment:read:own"]
}
```

**Available scopes**

| Scope | Permission |
|-------|-----------|
| `payment:create` | Create new payments |
| `payment:read:own` | Read own payments |
| `payment:read:all` | Read all payments (admin/support only) |
| `payment:refund` | Issue refunds |
| `user:read` | Read user profiles |
| `user:write` | Create/update users |

**Response `201 Created`**
```json
{
  "client_id": "cl_a1b2c3d4e5f6",
  "client_secret": "cs_SECRET_SHOWN_ONCE_STORE_NOW",
  "name": "Payment Integration App",
  "allowed_scopes": ["payment:create", "payment:read:own"]
}
```

---

### POST /api/v1/oauth2/token

Issues an access token for a registered M2M client. Uses `application/x-www-form-urlencoded` per RFC 6749.

**Content-Type:** `application/x-www-form-urlencoded`

**Request body (form fields)**
```
grant_type=client_credentials
&client_id=cl_a1b2c3d4e5f6
&client_secret=cs_SECRET_SHOWN_ONCE_STORE_NOW
&scope=payment:create payment:read:own
```

**Response `200 OK`**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_in": 3600,
  "scope": "payment:create payment:read:own"
}
```

**Errors**

| Status | Condition |
|--------|-----------|
| 400 | Unsupported `grant_type` or invalid scope |
| 401 | Invalid `client_id` / `client_secret` |

---

### GET /api/v1/oauth2/clients

Lists all OAuth2 clients owned by the authenticated user.

**Response `200 OK`**
```json
[
  {
    "client_id": "cl_a1b2c3d4e5f6",
    "name": "Payment Integration App",
    "allowed_scopes": ["payment:create"],
    "status": "active"
  }
]
```

---

### DELETE /api/v1/oauth2/clients/{client_id}

Revokes an OAuth2 client. Any tokens issued to this client will fail introspection.

**Response `204 No Content`**

---

## Payment Gateway API

All payment endpoints route through the Auth Service, which enforces RBAC before proxying to the Payment Service. This is the recommended integration path for external clients.

### POST /api/v1/gateway/payments

Creates a new payment. Requires `MERCHANT` or `ADMIN` role.

**Headers required:** `Authorization: Bearer <access_token>`

**Request**
```json
{
  "amount": "99.99",
  "currency": "USD",
  "method": "card",
  "description": "Order #12345",
  "idempotency_key": "order-12345-attempt-1"
}
```

| Field | Type | Required | Rules |
|-------|------|----------|-------|
| `amount` | string | ✓ | Decimal string (e.g. `"99.99"`). **Never float.** Max 4 decimal places. |
| `currency` | string | ✓ | ISO 4217 code (e.g. `"USD"`, `"EUR"`, `"GBP"`) |
| `method` | string | ✓ | `card` \| `bank_transfer` \| `wallet` |
| `description` | string | — | Max 512 chars |
| `idempotency_key` | string | ✓ | 8–128 chars. Unique per payment attempt. Same key returns existing payment on retry. |

> **Important:** The `idempotency_key` is your protection against double charges. If a request times out, retry with the **same key** — the API returns the original payment instead of creating a duplicate.

**Response `201 Created`**
```json
{
  "id": "pay_7f8e9d0a-1b2c-3d4e-5f6g-7h8i9j0k1l2m",
  "merchant_id": "550e8400-e29b-41d4-a716-446655440000",
  "customer_id": "660f9511-f30c-52e5-b827-557766551111",
  "amount": "99.99",
  "currency": "USD",
  "method": "card",
  "status": "pending",
  "idempotency_key": "order-12345-attempt-1",
  "description": "Order #12345",
  "created_at": "2024-01-15T12:00:00Z"
}
```

**Payment status lifecycle**

| Status | Meaning |
|--------|---------|
| `pending` | Payment created, awaiting processing |
| `processing` | Payment being processed by payment rail |
| `completed` | Payment successfully settled |
| `failed` | Payment failed (see `failure_reason`) |
| `refunded` | Payment refunded to customer |

**Errors**

| Status | Condition |
|--------|-----------|
| 403 | Insufficient permissions (not MERCHANT/ADMIN) |
| 422 | Validation error (invalid amount format, unsupported method) |
| 409 | Idempotency key collision with different parameters |

---

### GET /api/v1/gateway/payments/{payment_id}

Retrieves a payment by ID. MERCHANT role can only read their own payments. ADMIN/SUPPORT can read all.

**Response `200 OK`** — same shape as create response with all fields populated.

---

### POST /api/v1/gateway/payments/{payment_id}/refund

Issues a refund for a completed payment. Requires `ADMIN` role or the original merchant.

**Response `200 OK`** — payment with `status: "refunded"`.

**Errors**

| Status | Condition |
|--------|-----------|
| 422 | Payment is not in `completed` status |
| 403 | Caller does not have refund permission |

---

## Payment Service API (direct, internal)

The Payment Service is not directly exposed to the public internet. These endpoints are called by the Auth Service gateway. Documented here for internal service-to-service integrations.

**Base:** `http://payment-service:8080` (cluster-internal)  
**Authentication:** `Authorization: Bearer <inter-service-jwt>`  
**Headers:** `X-Merchant-ID`, `X-Request-ID`, `traceparent`

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/payments` | Create payment |
| `GET` | `/api/v1/payments` | List payments (`?page=1&page_size=20`) |
| `GET` | `/api/v1/payments/:id` | Get payment by ID |
| `POST` | `/api/v1/payments/:id/complete` | Transition to completed |
| `POST` | `/api/v1/payments/:id/refund` | Transition to refunded |
| `GET` | `/health/live` | Liveness probe |
| `GET` | `/health/ready` | Readiness probe (checks DB) |
| `GET` | `/metrics` | Prometheus metrics |

**List payments response**
```json
{
  "data": [ { ...payment objects... } ],
  "total": 42,
  "page": 1,
  "page_size": 20,
  "has_more": true
}
```

---

## Error Reference

All errors use [RFC 7807 Problem+JSON](https://www.rfc-editor.org/rfc/rfc7807):

```json
{
  "type": "https://errors.payment-platform.io/validation-error",
  "title": "Validation Error",
  "status": 422,
  "detail": "One or more fields failed validation",
  "instance": "/api/v1/gateway/payments",
  "request_id": "req_a1b2c3d4",
  "violations": [
    { "field": "amount", "message": "must be a positive decimal string" }
  ]
}
```

| `type` URI | HTTP Status | Meaning |
|------------|------------|---------|
| `.../unauthorized` | 401 | Missing or invalid Bearer token |
| `.../invalid-token` | 401 | Token expired, revoked, or signature invalid |
| `.../forbidden` | 403 | Authenticated but insufficient permissions |
| `.../not-found` | 404 | Resource does not exist |
| `.../conflict` | 409 | Duplicate resource (email, idempotency key mismatch) |
| `.../validation-error` | 422 | Request body failed field validation |
| `.../state-transition-error` | 422 | Payment status transition not allowed |
| `.../invalid-uuid` | 400 | UUID format is invalid |
| `.../internal-error` | 500 | Unexpected server error |

---

## Rate Limits

Enforced at the Kong API Gateway layer. Limits are per-IP for unauthenticated endpoints and per-JWT `sub` for authenticated endpoints.

| Endpoint group | Limit |
|----------------|-------|
| `POST /api/v1/auth/login` | 10 req/min (brute-force protection) |
| `POST /api/v1/auth/register` | 5 req/min |
| `POST /api/v1/gateway/payments` | 50 req/min per merchant |
| `GET *` | 200 req/min |
| Global | 1000 req/min per IP |

When a rate limit is exceeded:
```http
HTTP/1.1 429 Too Many Requests
Retry-After: 30
X-RateLimit-Limit: 50
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1705312260
```
```json
{
  "type": "https://errors.payment-platform.io/rate-limited",
  "title": "Too Many Requests",
  "status": 429,
  "detail": "Rate limit exceeded. Retry after 30 seconds."
}
```
