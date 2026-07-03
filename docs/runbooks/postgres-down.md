# Runbook: PostgreSQL Down

**Alert:** `PostgresAuthDown` (severity: critical) / `PostgresPaymentDown` (severity: critical)  
**Fires when:** `up{job="postgres-auth"}` or `up{job="postgres-payment"}` == 0 for 1 minute  
**Impact:** Complete service outage. All logins fail (PostgresAuthDown) or all payments fail (PostgresPaymentDown).

---

## Immediate Actions (< 5 min)

### 1. Confirm the alert is real

```bash
# Check if the pod exists and its state
kubectl get pods -n payments -l app.kubernetes.io/name=auth-postgres

# Check pod events
kubectl describe pod auth-postgres-0 -n payments | tail -30

# Try to connect directly
kubectl exec -n payments auth-postgres-0 -- pg_isready -U auth_user -d auth_db
```

### 2. Check if it's a network issue (not a DB crash)

```bash
# Test from the auth-service pod
kubectl exec -n payments deployment/auth-service -- \
  python3 -c "import socket; socket.connect(('auth-postgres', 5432))"

# Check NetworkPolicy is not blocking
kubectl get networkpolicy -n payments
```

### 3. Check pod logs for crash reason

```bash
kubectl logs auth-postgres-0 -n payments --tail=100 | grep -E "FATAL|ERROR|PANIC"
```

---

## Common Causes and Fixes

### Cause A: OOMKilled (most common)

```bash
# Check if OOMKilled
kubectl describe pod auth-postgres-0 -n payments | grep -A5 "Last State"
# → OOMKilled means PostgreSQL ran out of memory

# Fix: increase memory limit in StatefulSet
kubectl edit statefulset auth-postgres -n payments
# → increase resources.limits.memory from 1Gi to 2Gi

# Restart
kubectl rollout restart statefulset/auth-postgres -n payments
kubectl rollout status statefulset/auth-postgres -n payments --timeout=120s
```

**Prevention:** `PostgresConnectionPoolSaturation` alert should fire first. Each connection uses ~5MB. Check `max_connections` in the postgres config.

### Cause B: Disk full

```bash
# Check PVC usage
kubectl exec -n payments auth-postgres-0 -- df -h /var/lib/postgresql/data

# If disk > 95% full:
# 1. Immediate: enable VACUUM to reclaim dead rows
kubectl exec -n payments auth-postgres-0 -- \
  psql -U auth_user -d auth_db -c "VACUUM VERBOSE ANALYZE;"

# 2. Check for table bloat
kubectl exec -n payments auth-postgres-0 -- \
  psql -U auth_user -d auth_db -c "
    SELECT schemaname, tablename,
           pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size
    FROM pg_tables ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC LIMIT 10;"

# 3. Resize PVC (requires cluster support for volume expansion)
kubectl patch pvc data-auth-postgres-0 -n payments \
  -p '{"spec":{"resources":{"requests":{"storage":"50Gi"}}}}'
```

### Cause C: Startup probe failed / pod evicted

```bash
# Check if pod was evicted
kubectl get events -n payments --sort-by='.lastTimestamp' | grep -i evict

# Reschedule the pod
kubectl delete pod auth-postgres-0 -n payments
# StatefulSet will recreate it automatically
kubectl rollout status statefulset/auth-postgres -n payments --timeout=120s
```

### Cause D: Corrupted data directory

```bash
# Check PostgreSQL logs for corruption message
kubectl logs auth-postgres-0 -n payments | grep "invalid page"

# If data is corrupted: restore from backup
# 1. Scale down services to stop writes
kubectl scale deployment/auth-service --replicas=0 -n payments

# 2. Restore from last known good backup
# (procedure depends on backup solution — RDS snapshot or pg_dump)

# 3. Scale services back up
kubectl scale deployment/auth-service --replicas=3 -n payments
```

---

## After Recovery

```bash
# 1. Verify health
kubectl exec -n payments auth-postgres-0 -- pg_isready
kubectl exec -n payments deployment/auth-service -- wget -qO- localhost:8000/health/ready

# 2. Check that auth-service reconnected (check logs)
kubectl logs -n payments deployment/auth-service --tail=20 | jq 'select(.event=="service_ready")'

# 3. Update Slack incident thread with root cause and timeline

# 4. Create post-mortem ticket if outage > 5 minutes
```

---

## Prevention

- `PersistentVolumeNearlyFull` alert fires at 80% disk usage — act before 100%
- `PostgresConnectionPoolSaturation` alert fires at 80% connections — add PgBouncer
- Configure automated daily backups (pg_dump to S3 or RDS automated snapshots)
- Monitor `pg_stat_activity` for long-running transactions (>5 min) — they block VACUUM
