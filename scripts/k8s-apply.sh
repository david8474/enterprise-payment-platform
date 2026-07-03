#!/usr/bin/env bash
# scripts/k8s-apply.sh — Apply all K8s manifests in correct dependency order.
# Usage:
#   ./scripts/k8s-apply.sh staging    (dry-run with kustomize staging overlay)
#   ./scripts/k8s-apply.sh production (apply to production cluster)
#   ./scripts/k8s-apply.sh base       (apply base manifests directly)
#
# Requirements: kubectl >= 1.28, kustomize >= 5.0
set -euo pipefail

OVERLAY=${1:-staging}
DRY_RUN=${DRY_RUN:-false}
KUBECTL_ARGS=""

if [ "$DRY_RUN" = "true" ]; then
  KUBECTL_ARGS="--dry-run=client"
  echo "==> DRY RUN mode"
fi

echo "==> Applying overlay: $OVERLAY"
KUSTOMIZE_DIR="infrastructure/k8s/overlays/$OVERLAY"

if [ ! -d "$KUSTOMIZE_DIR" ]; then
  echo "ERROR: overlay '$OVERLAY' not found at $KUSTOMIZE_DIR"
  exit 1
fi

# 1. Namespace and RBAC first (everything else depends on namespace existing)
echo "==> [1/6] Applying namespace and RBAC..."
kubectl apply -f infrastructure/k8s/base/namespace-rbac.yaml $KUBECTL_ARGS

# 2. ConfigMaps (referenced by Deployments)
echo "==> [2/6] Applying ConfigMaps..."
kubectl apply -f infrastructure/k8s/base/configmaps.yaml $KUBECTL_ARGS

# 3. Secrets template (shows schema; real values come from Vault/Sealed Secrets)
echo "==> [3/6] Secrets schema (actual values managed by Vault/External Secrets)..."
echo "    NOTE: Populate secrets before applying workloads."
echo "    See infrastructure/secrets/external-secrets.yaml for Vault sync config."

# 4. Databases (StatefulSets)
echo "==> [4/6] Applying databases..."
kubectl apply -f infrastructure/k8s/databases/postgres.yaml $KUBECTL_ARGS
kubectl apply -f infrastructure/k8s/databases/redis.yaml $KUBECTL_ARGS

# 5. Wait for databases to be ready
if [ "$DRY_RUN" = "false" ]; then
  echo "==> Waiting for postgres-auth..."
  kubectl rollout status statefulset/postgres-auth -n payments --timeout=120s
  echo "==> Waiting for postgres-payment..."
  kubectl rollout status statefulset/postgres-payment -n payments --timeout=120s
  echo "==> Waiting for redis..."
  kubectl rollout status statefulset/redis -n payments --timeout=60s
fi

# 6. Application services via kustomize
echo "==> [5/6] Applying application services (kustomize overlay: $OVERLAY)..."
kubectl apply -k "$KUSTOMIZE_DIR" $KUBECTL_ARGS

# 7. Networking
echo "==> [6/6] Applying networking (Ingress + NetworkPolicies)..."
kubectl apply -f infrastructure/k8s/networking/network-policies.yaml $KUBECTL_ARGS
kubectl apply -f infrastructure/k8s/networking/ingress.yaml $KUBECTL_ARGS

# 8. Kong Gateway
echo "==> Applying Kong API Gateway..."
kubectl apply -f infrastructure/k8s/kong/deployment.yaml $KUBECTL_ARGS

if [ "$DRY_RUN" = "false" ]; then
  echo "==> Waiting for auth-service rollout..."
  kubectl rollout status deployment/auth-service -n payments --timeout=300s
  echo "==> Waiting for payment-service rollout..."
  kubectl rollout status deployment/payment-service -n payments --timeout=300s

  echo ""
  echo "==> Deployment complete!"
  echo ""
  echo "Pod status:"
  kubectl get pods -n payments
  echo ""
  echo "HPA status:"
  kubectl get hpa -n payments
fi
