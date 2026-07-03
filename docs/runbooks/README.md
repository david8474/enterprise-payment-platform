# Runbooks Index

Alert-by-alert troubleshooting guides for on-call engineers. Every `critical` alert in `payment_alerts.yaml` has a corresponding runbook here.

## Critical Alerts (page immediately)

| Alert | Runbook | SLO Impact |
|-------|---------|-----------|
| `PaymentServiceErrorBudgetBurnFast` | [error-budget-burn.md](error-budget-burn.md) | Direct SLO violation |
| `AuthServiceErrorBudgetBurnFast` | [error-budget-burn.md](error-budget-burn.md) | All payments fail if auth is down |
| `PaymentThroughputZero` | [payment-throughput-zero.md](payment-throughput-zero.md) | Zero revenue processing |
| `AuthLoginFailureSpike` | [brute-force-detection.md](brute-force-detection.md) | Security incident |
| `PostgresAuthDown` / `PostgresPaymentDown` | [postgres-down.md](postgres-down.md) | Full service outage |
| `RedisDown` | [redis-down.md](redis-down.md) | Auth degraded, revocation broken |
| `KafkaConsumerLagCritical` | [kafka-lag.md](kafka-lag.md) | Notifications severely delayed |
| `PodCrashLooping` | [pod-crash-loop.md](pod-crash-loop.md) | Reduced capacity / outage |

## Warning Alerts (Slack, no page)

| Alert | Runbook |
|-------|---------|
| `PaymentHighLatencyP95` / `P99` | [payment-latency.md](payment-latency.md) |
| `AuthHighLatencyP95` | [auth-latency.md](auth-latency.md) |
| `PostgresConnectionPoolSaturation` | [postgres-connections.md](postgres-connections.md) |
| `RedisMemorySaturation` | [redis-memory.md](redis-memory.md) |
| `PaymentHighRefundRate` | [high-refund-rate.md](high-refund-rate.md) |
| `PersistentVolumeNearlyFull` | [pvc-full.md](pvc-full.md) |

## First 5 minutes checklist (any critical alert)

```bash
# 1. Check pod status
kubectl get pods -n payments

# 2. Check recent pod events
kubectl describe pod -l app.kubernetes.io/name=<service> -n payments | tail -40

# 3. Check logs for errors
kubectl logs -l app.kubernetes.io/name=<service> -n payments --tail=100 | jq 'select(.level=="error")'

# 4. Check if the service answers
kubectl exec -n payments deployment/<service> -- wget -qO- http://localhost:<port>/health/ready

# 5. Check Grafana dashboard
# https://grafana.internal.example.com/d/payment-service-v1
```
