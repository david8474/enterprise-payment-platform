# Runbook: Brute Force / Login Failure Spike

**Alert:** `AuthLoginFailureSpike`  
**Severity:** critical  
**Fires when:** `platform:auth_login_failure:rate5m > 10` (10 failures/sec) for 2 minutes  
**Impact:** Potential credential stuffing or brute-force attack. Accounts may be locked out.

---

## Immediate Actions (< 3 min)

### 1. Confirm the scope

```bash
# Current failure rate
curl -s 'http://prometheus:9090/api/v1/query?query=platform:auth_login_failure:rate5m' \
  | jq '.data.result[0].value[1]'

# Is it one IP or distributed?
kubectl logs -n payments deployment/auth-service --since=5m \
  | jq 'select(.event=="login_failed") | .ip_address' \
  | sort | uniq -c | sort -rn | head -20
```

### 2. Check account lockout rate

```bash
# How many accounts are being locked out?
curl -s 'http://prometheus:9090/api/v1/query?query=platform:auth_lockout:rate5m' \
  | jq '.data.result[0].value[1]'
```

### 3. Check if legitimate users are affected

```bash
# Are any real users unable to log in? (Check support Slack channel)
# Also check login SUCCESS rate alongside failure rate
curl -s 'http://prometheus:9090/api/v1/query?query=sum(rate(auth_login_total{status="success"}[5m]))' \
  | jq '.data.result[0].value[1]'
```

---

## Mitigation Steps

### If attacks from a single IP or ASN

```bash
# Block the IP at Kong (immediate, no deployment needed)
curl -X POST http://kong:8001/plugins \
  -d "name=ip-restriction" \
  -d "config.deny[]=<ATTACKER_IP>"

# Or add to Kong IP restriction plugin if already installed
kubectl edit configmap kong-config -n payments
# Add the IP to the ip_block_list
```

### If distributed attack (many IPs, same email pattern)

```bash
# Enable aggressive rate limiting on /auth/login (reduce from 10/min to 2/min)
kubectl edit configmap kong-config -n payments
# Update the login rate limit plugin: config.minute=2

# Apply Kong config reload
kubectl rollout restart deployment/kong -n payments
```

### If specific accounts are targeted

```bash
# Lock accounts manually (sets locked_until to 24 hours from now)
kubectl exec -n payments auth-postgres-0 -- \
  psql -U auth_user -d auth_db -c "
    UPDATE users
    SET locked_until = NOW() + INTERVAL '24 hours',
        failed_login_attempts = 5
    WHERE email IN ('victim@example.com', 'victim2@example.com');"
```

### Notify affected users

If accounts were locked by the attack (false positive lockouts of real users):
1. Post announcement in-app or via email: "We detected unusual login activity. If you're having trouble logging in, please reset your password."
2. Support team can unlock accounts via the admin panel

---

## Forensics (after immediate response)

```bash
# Full log of failed logins in the last 30 minutes
kubectl logs -n payments deployment/auth-service --since=30m \
  | jq 'select(.event=="login_failed") | {time: .timestamp, email: .email, ip: .ip_address}' \
  | head -100

# Check if any accounts were successfully compromised (login success after many failures)
kubectl exec -n payments auth-postgres-0 -- \
  psql -U auth_user -d auth_db -c "
    SELECT email, failed_login_attempts, last_login_at
    FROM users
    WHERE failed_login_attempts > 0
    ORDER BY failed_login_attempts DESC
    LIMIT 20;"

# Cross-reference with payment activity
kubectl exec -n payments payment-postgres-0 -- \
  psql -U pay_user -d payment_db -c "
    SELECT merchant_id, COUNT(*), SUM(amount)
    FROM payments
    WHERE created_at > NOW() - INTERVAL '1 hour'
    GROUP BY merchant_id
    ORDER BY SUM(amount) DESC;"
```

---

## Post-Incident

1. File a security incident report
2. Consider enabling CAPTCHA on the login endpoint for the affected period
3. Coordinate with the security team to check if credential lists are being sold (HaveIBeenPwned API)
4. Review if IP-based rate limiting needs to be tightened globally
