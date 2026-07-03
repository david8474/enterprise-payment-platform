# Runbook: SLO Error Budget Burn Rate

**Alerts:** `PaymentServiceErrorBudgetBurnFast`, `AuthServiceErrorBudgetBurnFast`  
**Severity:** critical  
**Fires when:** Burn rate > 14× on both the 1-hour and 6-hour windows simultaneously  
**SLO target:** 99.9% availability (0.1% error budget per 30 days)

**What burn rate means:**  
- Burn rate 1× = consuming budget exactly at the allowed rate  
- Burn rate 14× = budget exhausted in ~2.1 days (720 hours / 14 = 51 hours)  
- Burn rate 720× = budget exhausted in 1 hour (entire month's budget in 1 hour)

---

## Immediate Actions (< 2 min)

### 1. Determine the scale of the problem

```bash
# Current error rate for payment-service (5-min window)
curl -s 'http://prometheus:9090/api/v1/query?query=job:http_error_ratio:rate5m{job="payment-service"}' \
  | jq '.data.result[0].value[1]'

# Current burn rate
curl -s 'http://prometheus:9090/api/v1/query?query=payment_service:slo_burn_rate:1h' \
  | jq '.data.result[0].value[1]'
```

### 2. Look at which endpoints are erroring

```bash
# Error breakdown by path and status code
curl -s 'http://prometheus:9090/api/v1/query?query=rate(http_requests_total{job="payment-service",status_code=~"5.."}[5m])' \
  | jq '.data.result[] | {path: .metric.path, status: .metric.status_code, rate: .value[1]}'
```

### 3. Check recent deployment

```bash
# Was there a deploy in the last 30 minutes?
kubectl rollout history deployment/payment-service -n payments
kubectl rollout history deployment/auth-service -n payments
```

---

## Diagnose by Error Type

### 5xx from payment-service → PostgreSQL issue

```bash
# Check payment-service logs for DB errors
kubectl logs -n payments deployment/payment-service --tail=50 | jq 'select(.level=="error")'

# Look for: "failed to begin transaction", "connection pool exhausted", "context deadline exceeded"
# If DB errors → see postgres-down.md or postgres-connections.md
```

### 5xx from payment-service → application panic

```bash
# Check for panics (Recovery middleware should catch these)
kubectl logs -n payments deployment/payment-service --tail=50 | jq 'select(.message=="panic recovered")'

# If panics → check recent code changes, consider rollback
kubectl rollout undo deployment/payment-service -n payments
```

### 5xx from auth-service → JWT / Redis issue

```bash
# Check auth-service logs
kubectl logs -n payments deployment/auth-service --tail=50 | jq 'select(.level=="error")'

# Is Redis up?
kubectl exec -n payments deployment/auth-service -- redis-cli -u $REDIS_URL ping
```

---

## Rollback Decision

Rollback immediately if:
- Burn rate > 100× (entire month's budget in < 8 hours)
- Error rate > 5% of requests
- Errors started within 30 minutes of a deployment

```bash
# Rollback payment-service
kubectl rollout undo deployment/payment-service -n payments
kubectl rollout status deployment/payment-service -n payments --timeout=300s

# Verify error rate drops after rollback (wait 2 min)
watch -n 15 'curl -s "http://prometheus:9090/api/v1/query?query=job:http_error_ratio:rate5m{job=\"payment-service\"}" | jq ".data.result[0].value[1]"'
```

---

## After Recovery

1. Confirm burn rate returns to < 1×
2. Post in #payments-incidents: what happened, what was done, current status
3. File post-mortem if outage > 5 minutes of > 1% error rate
4. Check remaining error budget: `1 - payment_service:slo_error_rate:1h / 0.001`
