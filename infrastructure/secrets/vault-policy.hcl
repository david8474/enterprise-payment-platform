# HashiCorp Vault: Secrets Management Policy
# Why Vault? Dynamic secret rotation, audit logging, fine-grained access control.
# K8s secrets are base64 only (not encrypted at rest without KMS); Vault provides
# encryption, rotation, TTLs, and a full audit trail — required for PCI-DSS.

# ── Policy: Auth Service ─────────────────────────────────────────────
path "secret/data/payment-platform/auth-service/*" {
  capabilities = ["read"]
}

path "database/creds/auth-service-role" {
  capabilities = ["read"]  # Dynamic DB credentials (rotate every 1h)
}

# ── Policy: Payment Service ──────────────────────────────────────────
path "secret/data/payment-platform/payment-service/*" {
  capabilities = ["read"]
}

path "database/creds/payment-service-role" {
  capabilities = ["read"]
}

# ── Vault Agent: Kubernetes Auth Method ─────────────────────────────
# vault auth enable kubernetes
# vault write auth/kubernetes/config \
#   kubernetes_host="https://$KUBERNETES_PORT_443_TCP_ADDR:443" \
#   token_reviewer_jwt="$(cat /var/run/secrets/kubernetes.io/serviceaccount/token)" \
#   kubernetes_ca_cert=@/var/run/secrets/kubernetes.io/serviceaccount/ca.crt

# ── Dynamic DB Secrets — Auth DB ────────────────────────────────────
# vault secrets enable database
# vault write database/config/auth-db \
#   plugin_name=postgresql-database-plugin \
#   allowed_roles="auth-service-role" \
#   connection_url="postgresql://{{username}}:{{password}}@postgres-auth:5432/auth_db" \
#   username="vault_root" \
#   password="$ROOT_PASSWORD"
#
# vault write database/roles/auth-service-role \
#   db_name=auth-db \
#   creation_statements="CREATE ROLE '{{name}}' WITH LOGIN PASSWORD '{{password}}' VALID UNTIL '{{expiration}}';
#     GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA public TO '{{name}}';" \
#   default_ttl="1h" \
#   max_ttl="24h"
