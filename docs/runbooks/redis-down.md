# Runbook: Redis Down

**Alert:** `RedisDown`  
**Severity:** critical  
**Fires when:** `up{job="redis"} == 0` for 1 minute  
**Impact:**
- Token logout does not take immediate effect (tokens remain valid until 15-min natural expiry)
- Token refresh idempotency is broken (same refresh token may be accepted twice)
- Login failure counters and account lockouts are not persisted
- OAuth2 client credential tokens may be duplicated

---

## Immediate Actions (< 3 min)

### 1. Confirm Redis is actually down

```bash
# Check pod status
kubectl get pods -n payments -l app.kubernetes.io/name=redis

# Try connecting
kubectl exec -n payments redis-0 -- redis-cli ping
# Expected: PONG
```

### 2. Check if auth-service has degraded gracefully

The auth-service has error handling for Redis unavailability — it logs an error but does not crash. Verify:

```bash
kubectl logs -n payments deployment/auth-service --tail=20 \
  | jq 'select(.event | test("redis|blacklist")) | {event, error, level}'
```

### 3. Check service health endpoints

```bash
# Auth-service readiness probe checks Redis — it will return 503 if Redis is down
curl -sf http://auth-service:8000/health/ready | jq .
# Expected during Redis outage: {"status":"not_ready","checks":{"database":"ok","redis":"error"}}
```

---

## Recovery Steps

### Redis pod crash / OOMKilled

```bash
# Check last state
kubectl describe pod redis-0 -n payments | grep -A5 "Last State"

# If OOMKilled: increase memory limit
kubectl edit statefulset redis -n payments
# Increase resources.limits.memory from 512Mi to 1Gi

# Restart
kubectl rollout restart statefulset/redis -n payments
kubectl rollout status statefulset/redis -n payments --timeout=120s

# Verify
kubectl exec -n payments redis-0 -- redis-cli ping
```

### Redis data persistence (AOF)

Redis is configured with AOF persistence. On restart, it replays the AOF file. Verify data was recovered:

```bash
# Count keys (should be non-zero if AOF recovered successfully)
kubectl exec -n payments redis-0 -- redis-cli DBSIZE

# Check AOF file size
kubectl exec -n payments redis-0 -- ls -lh /data/appendonly.aof
```

### If AOF is corrupted

```bash
# Redis includes an AOF repair tool
kubectl exec -n payments redis-0 -- redis-check-aof --fix /data/appendonly.aof

# If repair fails: accept data loss and restart with empty state
# (Impact: all blacklisted tokens are no longer blacklisted until natural expiry)
kubectl exec -n payments redis-0 -- rm /data/appendonly.aof
kubectl rollout restart statefulset/redis -n payments
```

**Impact of empty Redis state:**
- Any tokens that were explicitly logged out in the last 15 minutes are no longer blacklisted
- Maximum exposure window: 15 minutes (access token TTL)
- Refresh tokens: users may need to re-login after the next refresh attempt

---

## After Recovery

```bash
# 1. Verify auth-service readiness probe passes
curl -sf http://auth-service:8000/health/ready | jq .checks.redis
# Expected: "ok"

# 2. Confirm Prometheus shows Redis as up
curl -s 'http://prometheus:9090/api/v1/query?query=up{job="redis"}' \
  | jq '.data.result[0].value[1]'
# Expected: "1"

# 3. Monitor error rate for 10 minutes post-recovery
watch -n 30 'curl -s "http://prometheus:9090/api/v1/query?query=job:http_error_ratio:rate5m{job=\"auth-service\"}" | jq ".data.result[0].value[1]"'
```

---

## Prevention

- `RedisMemorySaturation` alert fires at 90% memory — act before OOM
- Redis AOF persistence is enabled — data survives restarts
- `maxmemory-policy allkeys-lru` ensures Redis evicts old keys rather than refusing writes
- Consider Redis Sentinel or Redis Cluster for automatic failover in production
