/**
 * k6 Smoke Load Test — Payment Platform
 *
 * WHY THIS TEST EXISTS
 * ─────────────────────
 * A smoke test runs at low VU count to verify:
 *   1. All critical endpoints respond correctly after a deploy.
 *   2. Latency SLOs are not regressed (p95 < 500ms).
 *   3. Error rate is below threshold (< 1%).
 *
 * This test is invoked by the CI/CD pipeline after staging deploy.
 * It gates the production deploy — a failing smoke test blocks promotion.
 *
 * THRESHOLDS (SLOs)
 * ─────────────────
 * p95 < 500ms  — 95% of requests complete in under 500ms.
 * p99 < 1000ms — 99% of requests complete in under 1 second.
 * errors < 1%  — Fewer than 1% of requests return 4xx/5xx.
 *
 * ENVIRONMENT VARIABLES
 * ──────────────────────
 * K6_BASE_URL      — Base URL of the environment (e.g. https://staging.payments.example.com)
 * K6_STAGING_TOKEN — Bearer token for authenticated endpoints
 */

import http from "k6/http";
import { check, group, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";

// ── Custom Metrics ──────────────────────────────────────────────────────────
const errorRate = new Rate("errors");
const authLatency = new Trend("auth_latency", true);
const paymentLatency = new Trend("payment_latency", true);

// ── Test Configuration ──────────────────────────────────────────────────────
export const options = {
  // Smoke profile: ramp up to 10 VUs over 30s, hold for 1 minute, ramp down.
  stages: [
    { duration: "30s", target: 10  },   // ramp up
    { duration: "60s", target: 10  },   // hold
    { duration: "15s", target: 0   },   // ramp down
  ],

  thresholds: {
    // Overall HTTP latency SLOs
    http_req_duration: ["p(95)<500", "p(99)<1000"],
    // Service-specific latency
    auth_latency:    ["p(95)<400"],
    payment_latency: ["p(95)<600"],
    // Error rate
    errors:             ["rate<0.01"],
    http_req_failed:    ["rate<0.01"],
  },
};

// ── Helpers ─────────────────────────────────────────────────────────────────
const BASE_URL = __ENV.K6_BASE_URL || "http://localhost:8000";
const TOKEN    = __ENV.K6_STAGING_TOKEN || "";

const authHeaders = {
  "Content-Type": "application/json",
  "Authorization": `Bearer ${TOKEN}`,
};

const jsonHeaders = {
  "Content-Type": "application/json",
};

/** Generate a unique idempotency key per virtual user + iteration */
function idempotencyKey() {
  return `k6-smoke-${__VU}-${__ITER}-${Date.now()}`;
}

// ── Setup: obtain a fresh auth token ────────────────────────────────────────
export function setup() {
  const res = http.post(
    `${BASE_URL}/auth/v1/login`,
    JSON.stringify({
      username: "smoke-test@example.com",
      password: __ENV.K6_SMOKE_PASSWORD || "SmokeTestPass1!",
    }),
    { headers: jsonHeaders }
  );

  if (res.status !== 200) {
    console.error(`Setup login failed: ${res.status} ${res.body}`);
    return { token: "" };
  }

  const body = JSON.parse(res.body);
  return { token: body.access_token };
}

// ── Main VU Script ───────────────────────────────────────────────────────────
export default function (data) {
  const token = data.token || TOKEN;
  const authedHeaders = {
    "Content-Type": "application/json",
    "Authorization": `Bearer ${token}`,
    "X-Request-ID": `k6-${__VU}-${__ITER}`,
  };

  // ── Scenario 1: Health checks (unauthenticated) ──────────────────────────
  group("health_checks", () => {
    const authHealth = http.get(`${BASE_URL}/auth/health/ready`);
    check(authHealth, {
      "auth-service liveness 200": (r) => r.status === 200,
    }) || errorRate.add(1);
    authLatency.add(authHealth.timings.duration);

    const payHealth = http.get(`${BASE_URL}/payments/health/ready`);
    check(payHealth, {
      "payment-service liveness 200": (r) => r.status === 200,
    }) || errorRate.add(1);
    paymentLatency.add(payHealth.timings.duration);
  });

  sleep(0.5);

  // ── Scenario 2: Token introspection ─────────────────────────────────────
  group("auth_introspect", () => {
    if (!token) return;

    const res = http.post(
      `${BASE_URL}/auth/v1/introspect`,
      JSON.stringify({ token }),
      { headers: authedHeaders }
    );

    const ok = check(res, {
      "introspect 200":   (r) => r.status === 200,
      "introspect active": (r) => {
        try { return JSON.parse(r.body).active === true; } catch { return false; }
      },
    });
    ok || errorRate.add(1);
    authLatency.add(res.timings.duration);
  });

  sleep(0.5);

  // ── Scenario 3: Create payment (authenticated) ───────────────────────────
  group("create_payment", () => {
    if (!token) return;

    const res = http.post(
      `${BASE_URL}/payments/v1/payments`,
      JSON.stringify({
        amount:          "10.00",
        currency:        "USD",
        payment_method:  "card",
        description:     "k6 smoke test",
        idempotency_key: idempotencyKey(),
      }),
      { headers: authedHeaders }
    );

    const ok = check(res, {
      "create payment 201":      (r) => r.status === 201,
      "payment has id":          (r) => {
        try { return !!JSON.parse(r.body).id; } catch { return false; }
      },
      "payment status pending":  (r) => {
        try { return JSON.parse(r.body).status === "pending"; } catch { return false; }
      },
    });
    ok || errorRate.add(1);
    paymentLatency.add(res.timings.duration);
  });

  sleep(1);

  // ── Scenario 4: List payments (pagination) ───────────────────────────────
  group("list_payments", () => {
    if (!token) return;

    const res = http.get(
      `${BASE_URL}/payments/v1/payments?page=1&page_size=10`,
      { headers: authedHeaders }
    );

    const ok = check(res, {
      "list payments 200": (r) => r.status === 200,
      "payments is array": (r) => {
        try { return Array.isArray(JSON.parse(r.body).items); } catch { return false; }
      },
    });
    ok || errorRate.add(1);
    paymentLatency.add(res.timings.duration);
  });

  sleep(1);
}

// ── Teardown ─────────────────────────────────────────────────────────────────
export function teardown(data) {
  if (!data.token) return;

  // Revoke the smoke-test session token to clean up Redis blacklist.
  http.post(
    `${BASE_URL}/auth/v1/logout`,
    JSON.stringify({ token: data.token }),
    {
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${data.token}`,
      },
    }
  );
}
