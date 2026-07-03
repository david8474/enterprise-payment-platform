# Scalability Guide

## Contents

1. [Current Scaling Configuration](#current-scaling-configuration)
2. [Scaling Triggers and Thresholds](#scaling-triggers-and-thresholds)
3. [Bottleneck Analysis](#bottleneck-analysis)
4. [Database Scaling](#database-scaling)
5. [Redis Scaling](#redis-scaling)
6. [Kafka Scaling](#kafka-scaling)
7. [Capacity Planning](#capacity-planning)
8. [Load Testing](#load-testing)
9. [Performance Targets](#performance-targets)

---

## Current Scaling Configuration

### Auth Service (Python / FastAPI)

```yaml
# infrastructure/k8s/auth-service/deployment.yaml
replicas: 3  (production) / 2 (staging)

resources:
  requests: { cpu: 250m, memory: 256Mi }
  limits:   { cpu: 1,    memory: 512Mi }

HPA:
  minReplicas: 3
  maxReplicas: 10
  triggers:
    - CPU utilization > 70%
    - Memory utilization > 80%
    - http_requests_per_second > 100 per pod
  scaleDown:
    stabilizationWindowSeconds: 300  # wait 5 min before scaling down
```

**Concurrency model:** FastAPI uses `asyncio` with `uvicorn` workers. Database queries use `asyncpg` (non-blocking). Each pod handles ~100 concurrent requests.

**Bottleneck:** bcrypt hashing during login is CPU-bound (rounds=12 ≈ 200ms per hash). Under sustained brute-force or legitimate login storms, CPU becomes the bottleneck before DB does. The HPA CPU trigger handles this automatically.

### Payment Service (Go / Gin)

```yaml
# infrastructure/k8s/payment-service/deployment.yaml
replicas: 3  (production) / 2 (staging)

resources:
  requests: { cpu: 250m, memory: 128Mi }
  limits:   { cpu: 2,    memory: 512Mi }

HPA:
  minReplicas: 3
  maxReplicas: 20
  triggers:
    - CPU utilization > 60%
    - http_requests_per_second > 200 per pod
  scaleUp:
    pods: { value: 4, periodSeconds: 60 }   # add 4 pods/min max
```

**Concurrency model:** Go goroutines handle requests concurrently. A single pod handles ~500 concurrent connections at low latency. Memory footprint is ~30MB per pod at idle.

**Bottleneck:** PostgreSQL write throughput (ACID commits). Under write-heavy load, the DB becomes the bottleneck before the service layer does. See [Database Scaling](#database-scaling).

---

## Scaling Triggers and Thresholds

### When to scale manually

```bash
# Check current pod count and resource pressure
kubectl top pods -n payments
kubectl get hpa -n payments

# Auth service at > 80% CPU for > 5 min → scale up
kubectl scale deployment/auth-service --replicas=8 -n payments

# Payment service backlog building → scale up
kubectl scale deployment/payment-service --replicas=12 -n payments
```

### Understanding HPA lag

HPAs check metrics every 15 seconds, but the `stabilizationWindowSeconds: 60` scaleUp delay means a new pod takes ~90 seconds from metric threshold to first request served (60s stabilization + 30s pod startup). For payment systems with sharp traffic spikes, consider:

1. **Predictive scaling** — pre-scale before known high-traffic periods (e.g., Black Friday, end-of-month billing)
2. **KEDA** (Kubernetes Event-Driven Autoscaling) for Kafka-lag-based scaling of the notification service

```bash
# Pre-scale for expected traffic surge
kubectl scale deployment/payment-service --replicas=15 -n payments

# Scale back down after event
kubectl scale deployment/payment-service --replicas=3 -n payments
```

---

## Bottleneck Analysis

### Tier 1 — Application Layer (horizontal scale: easy)

Both services are **stateless** — no session state is stored in pods. Scaling is linear: 10 pods handle 10× the traffic of 1 pod, bounded by the next tier.

*Recommended max: 20 pods per service before DB connections become the bottleneck.*

### Tier 2 — Database Layer (vertical + read replicas: moderate)

PostgreSQL is the primary bottleneck at scale.

**Write path** (payment creation): Each `INSERT INTO payments` requires an fsync. On `gp3` EBS at 16,000 IOPS, peak throughput is approximately **8,000 payment inserts/sec** per PostgreSQL instance before IOPS saturation.

**Read path** (payment queries): Add read replicas for `GET /payments` list queries. Route writes to primary, reads to replicas via a connection pool (PgBouncer or application-level routing).

```sql
-- Indexes already present (from 001_create_payments.sql)
CREATE INDEX idx_payments_merchant_id ON payments(merchant_id, created_at DESC);
CREATE INDEX idx_payments_idempotency ON payments(idempotency_key) WHERE status = 'pending';
CREATE INDEX idx_payments_status ON payments(status, created_at DESC);

-- Add if list queries become slow (covering index for common read path)
CREATE INDEX idx_payments_merchant_status ON payments(merchant_id, status, created_at DESC)
  INCLUDE (id, amount, currency, method);
```

**Connection pooling:** Each payment-service pod opens up to 25 connections (pgx pool). With 20 pods that's 500 connections. PostgreSQL default `max_connections=100`. **Deploy PgBouncer** before exceeding 5 payment-service pods to avoid connection exhaustion:

```bash
# Check current connection count
psql -c "SELECT count(*), state FROM pg_stat_activity GROUP BY state;"

# Alert fires at 80% of max_connections (PostgresConnectionPoolSaturation alert)
```

### Tier 3 — Redis (cluster mode: high effort)

Redis is used for:
1. Token blacklist (`blacklist:<jti>` SET with TTL)
2. Refresh token mapping (`refresh:<jti>` STRING with TTL)
3. Login failure counters (`lockout:<user_id>` INCR with TTL)

At 1M active sessions, Redis holds ~3M keys. Memory usage is approximately `3M keys × 200 bytes = 600MB`, well within typical Redis capacity.

**Upgrade path:** If memory exceeds 4GB, enable **Redis Cluster** mode (3 primary + 3 replica shards). Update `REDIS_URL` to use cluster mode client configuration.

### Tier 4 — Kafka (partition scaling: low effort)

Each `payment-events` topic partition is handled by one consumer instance. Default: 3 partitions → 3 notification service pods.

**Scaling rule:** Number of consumer pods ≤ number of partitions. If consumer lag exceeds 5,000 (alert fires), increase partitions before adding pods:

```bash
# Increase partitions (cannot reduce; choose carefully)
kafka-topics.sh --alter --topic payment-events \
  --partitions 6 \
  --bootstrap-server kafka:9092

# Then scale notification service
kubectl scale deployment/notification-service --replicas=6 -n payments
```

---

## Database Scaling

### Vertical scaling (first step)

Current: `db.r6g.large` (2 vCPU, 16GB RAM) in RDS configuration.

| Load | Recommended instance | Cost/month (est.) |
|------|---------------------|-------------------|
| < 500 tps | `db.r6g.large` | ~$200 |
| 500–2,000 tps | `db.r6g.xlarge` | ~$400 |
| 2,000–8,000 tps | `db.r6g.2xlarge` | ~$800 |
| > 8,000 tps | Read replicas + `db.r6g.4xlarge` | ~$1,600+ |

### Read replicas

Route read queries to a replica to free the primary for writes:

```python
# Example: Python SQLAlchemy read/write routing (not yet implemented)
# Add to app/infrastructure/database/session.py
write_engine = create_async_engine(settings.database_url)
read_engine = create_async_engine(settings.database_url_replica)
```

### Partitioning (for retention beyond 1 year)

```sql
-- Partition payments by month for efficient archival
CREATE TABLE payments_2024_01 PARTITION OF payments
  FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');
```

---

## Redis Scaling

### Monitoring thresholds

| Metric | Warning | Critical | Action |
|--------|---------|----------|--------|
| `redis_memory_used_bytes` | 70% of max | 90% of max | Increase `maxmemory` or cluster |
| `redis_connected_clients` | 500 | 900 | Add read replicas or reduce pool size |
| `redis_blocked_clients` | > 0 | > 10 | Investigate slow commands (`SLOWLOG GET`) |

```bash
# Redis memory inspection
redis-cli -h redis -p 6379 INFO memory | grep used_memory_human

# Key count by pattern
redis-cli -h redis -p 6379 DBSIZE
redis-cli -h redis -p 6379 SCAN 0 MATCH "blacklist:*" COUNT 1000
```

---

## Kafka Scaling

### Monitoring consumer lag

```bash
# Check lag for payment notification consumer group
kubectl exec -n payments kafka-0 -- \
  kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group payment-notification-group

# Output:
# TOPIC           PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG  CONSUMER-ID
# payment-events  0          12345           12350           5    notification-0
```

The `KafkaConsumerLagWarning` alert fires at 5,000 messages lag; `KafkaConsumerLagCritical` at 10,000.

---

## Capacity Planning

### Baseline assumptions

| Metric | Current target | Burst capacity |
|--------|---------------|----------------|
| Payments/second | 100 tps | 500 tps |
| Concurrent users | 10,000 | 50,000 |
| Auth logins/second | 200 rps | 1,000 rps |
| Data growth | 50 GB/year | 200 GB/year |

### Resource budget per 100 tps payment throughput

| Component | Pods | CPU | Memory | Storage |
|-----------|------|-----|--------|---------|
| Auth Service | 3 | 750m | 768Mi | — |
| Payment Service | 3 | 750m | 384Mi | — |
| PostgreSQL (payment) | 1 | 4 | 16Gi | 100Gi |
| Redis | 1 | 500m | 2Gi | 10Gi (AOF) |
| Kafka | 3 | 3 | 6Gi | 50Gi |
| OTel Collector | 2 | 200m | 512Mi | — |
| Total | | ~10 CPU | ~26Gi | ~160Gi |

Scale the above linearly with throughput. At 1,000 tps, expect ~10× resource consumption.

---

## Load Testing

### Smoke test (CI — after every staging deploy)

```bash
# Runs automatically in CI via grafana/run-k6-action
k6 run tests/load/smoke.js \
  -e K6_BASE_URL=https://staging.payments.example.com \
  -e K6_STAGING_TOKEN=$TOKEN
```

Thresholds: p95 < 500ms, errors < 1%, 10 VUs for 90 seconds.

### Soak test (weekly — staging)

```bash
# Run from tests/load/soak.js (create this based on smoke.js)
k6 run --duration 1h --vus 50 tests/load/soak.js \
  -e K6_BASE_URL=https://staging.payments.example.com

# What to watch:
# 1. Memory growth in auth-service and payment-service pods (should be stable)
# 2. PostgreSQL connection count (should plateau, not grow)
# 3. Redis memory growth (should plateau as TTLs expire old tokens)
```

### Spike test (monthly — staging)

```bash
# Simulate 10× normal load for 2 minutes
k6 run tests/load/spike.js  # ramp to 1000 VUs instantly, hold 2 min, ramp down
```

### Interpreting k6 results

```
data_received..................: 1.2 GB  13 MB/s
data_sent......................: 145 MB  1.6 MB/s
http_req_blocked...............: avg=1.2ms   p(95)=4.1ms
http_req_duration..............: avg=180ms   p(95)=420ms  p(99)=890ms  ← must be < 500ms p95
http_req_failed................: 0.05%                                  ← must be < 1%
vus............................: 100     min=100  max=100
```

---

## Performance Targets

These are the SLO targets that the CI smoke test and Prometheus alerts enforce:

| Endpoint | p50 target | p95 target | p99 target |
|----------|-----------|-----------|-----------|
| `POST /auth/login` | < 200ms | < 400ms | < 800ms |
| `POST /gateway/payments` | < 100ms | < 500ms | < 1000ms |
| `GET /gateway/payments/:id` | < 30ms | < 100ms | < 200ms |
| `GET /gateway/payments` (list) | < 50ms | < 200ms | < 400ms |
| `POST /auth/refresh` | < 50ms | < 150ms | < 300ms |

Login is the slowest endpoint due to bcrypt (200ms CPU-bound hashing). All other endpoints are I/O-bound (DB query + JSON serialization).

**If login P95 exceeds 400ms**, the bcrypt work factor can be lowered from 12 to 10. This reduces security margin but is acceptable above 10 rounds. Never go below 10 rounds in production.
