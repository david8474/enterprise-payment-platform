# Runbook: Payment Throughput Zero

**Alert:** `PaymentThroughputZero`  
**Severity:** critical  
**Fires when:** `rate(payment_created_total[5m]) == 0` during business hours (6:00–22:00 UTC) for 3 minutes  
**Impact:** Zero payments being processed — zero revenue. Every minute this continues is direct business loss.

---

## Immediate Actions (< 3 min)

### 1. Is the service even up?

```bash
# Health check from inside cluster
kubectl exec -n payments deployment/payment-service -- wget -qO- localhost:8080/health/ready
# Expected: {"status":"ok"}

# From outside (through Kong)
curl -sf https://payments.example.com/payments/health/ready
```

### 2. Can we create a payment manually?

```bash
# Get a test token
TOKEN=$(curl -sf -X POST https://payments.example.com/auth/v1/login \
  -H "Content-Type: application/json" \
  -d '{"email":"ops-test@example.com","password":"OpsTestPass1!"}' \
  | jq -r .access_token)

# Try creating a payment
curl -sf -X POST https://payments.example.com/auth/v1/gateway/payments \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "0.01",
    "currency": "USD",
    "method": "card",
    "description": "ops smoke test",
    "idempotency_key": "ops-test-'$(date +%s)'"
  }' | jq .
```

### 3. Check for errors on the create endpoint

```bash
# Payment-service error logs
kubectl logs -n payments deployment/payment-service --tail=100 \
  | jq 'select(.level=="error") | {message, error, path}'

# Recent 5xx on POST /api/v1/payments
curl -s 'http://prometheus:9090/api/v1/query?query=rate(http_requests_total{job="payment-service",path="/api/v1/payments",status_code=~"5.."}[5m])' \
  | jq '.data.result[0].value[1]'
```

---

## Common Causes

### Cause A: Database is down

```bash
# Check payment-db connectivity from payment-service
kubectl exec -n payments deployment/payment-service -- \
  psql "$DATABASE_URL" -c "SELECT 1;" 2>&1
# If this fails → see runbooks/postgres-down.md
```

### Cause B: Auth service not forwarding requests (RBAC or circuit breaker open)

```bash
# Check if auth-service circuit breaker is open
kubectl logs -n payments deployment/auth-service --tail=50 \
  | jq 'select(.event | test("circuit")) | {event, state}'

# If circuit is open: wait 30s for automatic reset, or restart auth-service
kubectl rollout restart deployment/auth-service -n payments
```

### Cause C: Kong not routing to auth-service

```bash
# Check Kong upstream health
curl -s http://kong:8001/upstreams/auth-service/health | jq .

# Check Kong access log for POST /auth/v1/gateway/payments
kubectl logs -n payments deployment/kong --tail=50 | grep "POST /auth"
```

### Cause D: Kafka publisher blocking (payment created but not published)

```bash
# Check if payments are being created but Kafka is timing out
kubectl logs -n payments deployment/payment-service --tail=50 \
  | jq 'select(.message | test("kafka|publish")) | {message, error}'

# Check Kafka broker health
kubectl exec -n payments kafka-0 -- \
  kafka-broker-api-versions.sh --bootstrap-server localhost:9092
```

**Note:** If Kafka is down but DB is up, payments can still be created — Kafka publish is async. However if the publisher blocks the request goroutine (should not with current implementation), this would cause the throughput to drop.

### Cause E: All payment-service pods crash-looping

```bash
kubectl get pods -n payments -l app.kubernetes.io/name=payment-service
# If STATUS=CrashLoopBackOff → see runbooks/pod-crash-loop.md
```

---

## Escalation

If throughput does not recover within 10 minutes:
1. Page the payments team lead
2. Notify the support team to prepare for customer enquiries
3. Check if any batch job, bulk import, or external partner is also reporting failures
4. Consider activating the payment service maintenance page via Kong plugin
