# Runbook: Pod Crash Loop

**Alert:** `PodCrashLooping`  
**Severity:** critical  
**Fires when:** `increase(kube_pod_container_status_restarts_total{namespace="payments"}[15m]) > 3`  
**Impact:** Reduced capacity. If all pods of a service are crash-looping, complete outage.

---

## Immediate Actions (< 5 min)

### 1. Identify the affected pod and service

```bash
# See all pods and restart counts
kubectl get pods -n payments --sort-by='.status.containerStatuses[0].restartCount'

# Get last state details
kubectl describe pod <POD_NAME> -n payments | grep -A10 "Last State"
```

### 2. Read the crash logs

```bash
# Logs from the previous (crashed) container instance
kubectl logs <POD_NAME> -n payments --previous | tail -50 | jq .

# If not JSON (crash before logging initialised)
kubectl logs <POD_NAME> -n payments --previous | tail -50
```

### 3. Check events

```bash
kubectl get events -n payments --sort-by='.lastTimestamp' | tail -20
```

---

## Common Causes

### OOMKilled — Out of Memory

```bash
kubectl describe pod <POD_NAME> -n payments | grep OOMKilled
# → "OOMKilled" in Last State

# Fix: increase memory limit
kubectl set resources deployment/payment-service -n payments \
  --limits=memory=1Gi --requests=memory=256Mi

# Long-term: profile memory usage with pprof (payment-service exposes /debug/pprof)
kubectl port-forward deployment/payment-service 6060:6060 -n payments &
curl http://localhost:6060/debug/pprof/heap > heap.prof
go tool pprof heap.prof
```

### Startup probe failure — migrations taking too long

```bash
# Auth-service runs Alembic migrations on startup. If migrations take > 90s, startup probe fails.
kubectl logs <POD_NAME> -n payments | grep -E "alembic|migration|startup"

# Fix: increase startupProbe.failureThreshold
kubectl edit deployment/auth-service -n payments
# startupProbe.failureThreshold: 90 → 180 (allows 3 minutes)
```

### Misconfigured environment variable — service exits immediately

```bash
# Check pod logs for startup errors
kubectl logs <POD_NAME> -n payments --previous | head -20

# Common: JWT secret too short
# → "jwt_secret_key must be at least 32 characters"
# Fix: update the Vault secret and restart

# Common: Cannot connect to database (wrong host/password)
# → "failed to connect to postgres"
# Fix: verify DATABASE_URL in ConfigMap or Vault secret
```

### Image pull failure

```bash
kubectl describe pod <POD_NAME> -n payments | grep -A5 "Warning"
# Look for: "Failed to pull image", "ImagePullBackOff"

# Fix: verify image exists in GHCR
crane digest ghcr.io/your-org/payment-platform/payment-service:sha-<SHA>

# If image was deleted accidentally: rebuild and push
# cd services/payment-service && docker build -t ghcr.io/.../payment-service:sha-<SHA> .
# docker push ghcr.io/.../payment-service:sha-<SHA>
```

---

## Emergency Rollback

If crash-loop started after a deployment:

```bash
# Roll back to previous revision
kubectl rollout undo deployment/payment-service -n payments
kubectl rollout status deployment/payment-service -n payments --timeout=300s

# Verify pods are stable
watch kubectl get pods -n payments
```

---

## After Recovery

```bash
# Confirm pod is running and stable
kubectl get pods -n payments -l app.kubernetes.io/name=payment-service
# All pods should show Running, 0 restarts

# Verify health endpoints
kubectl exec -n payments deployment/payment-service -- wget -qO- localhost:8080/health/ready

# Monitor for 10 minutes
watch -n 30 'kubectl get pods -n payments --sort-by=".status.containerStatuses[0].restartCount"'
```
