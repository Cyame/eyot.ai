#!/usr/bin/env bash
# Eyot one-click deploy/update to orbstack K8s cluster.
#
# This script is IDEMPOTENT: re-running it updates resources in place.
# It applies the PostgreSQL, backend, and portal manifests, reconciles the
# two Secrets, waits for readiness, runs Alembic, and prints final status.
#
# USAGE:
#   ./scripts/deploy-to-orbstack.sh           # full deploy
#   ./scripts/deploy-to-orbstack.sh --status  # only show current state
#   ./scripts/deploy-to-orbstack.sh --logs    # tail recent backend logs
#
# EXIT CODES:
#   0 = success; 1 = orbstack/tooling unreachable; 2 = images missing
#   3 = pods not Ready within timeout; 4 = alembic failed
#
# See `.omo/evidence/orbstack-operations.md` for operational conventions.

set -euo pipefail

NS="eyot"
KUBECTL_TIMEOUT="${KUBECTL_TIMEOUT:-180}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
MANIFEST_DIR="$ROOT_DIR/eyot-artifacts/k8s"
MODE="deploy"

log() { printf '\033[1;34m[deploy]\033[0m %s\n' "$*"; }
err() { printf '\033[1;31m[deploy]\033[0m %s\n' "$*" >&2; }
ok() { printf '\033[1;32m[deploy]\033[0m %s\n' "$*"; }
usage() { sed -n '2,21p' "$0"; exit 0; }

case "${1:-deploy}" in
  --help|-h) usage ;;
  --status) MODE="status" ;;
  --logs) MODE="logs" ;;
  deploy|"") MODE="deploy" ;;
  *) err "Unknown option: $1"; usage >&2; exit 1 ;;
esac

require_command() {
  command -v "$1" >/dev/null 2>&1 || { err "$1 not found"; exit 1; }
}

require_command kubectl

CURRENT_CONTEXT="$(kubectl config current-context 2>/dev/null || printf 'none')"
log "K8s context: $CURRENT_CONTEXT"
if [[ "$CURRENT_CONTEXT" != "orbstack" ]]; then
  err "Unexpected K8s context '$CURRENT_CONTEXT'; only orbstack is allowed"
  exit 1
fi

if ! kubectl cluster-info >/dev/null 2>&1; then
  err "Kubernetes cluster is unreachable; start OrbStack Kubernetes first"
  exit 1
fi

show_status() {
  printf '%s\n' '=== pods ==='
  kubectl get pods -n "$NS" 2>/dev/null || true
  printf '%s\n' '=== services ==='
  kubectl get svc -n "$NS" 2>/dev/null || true
  printf '%s\n' '=== recent backend events ==='
  kubectl get events -n "$NS" --sort-by='.lastTimestamp' 2>/dev/null | tail -10 || true
}

if [[ "$MODE" == "status" ]]; then
  show_status
  exit 0
fi

if [[ "$MODE" == "logs" ]]; then
  POD="$(kubectl get pod -l app=eyot-backend -n "$NS" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "$POD" ]] || { err "No backend pod found in namespace $NS"; exit 1; }
  kubectl logs -n "$NS" "$POD" --tail=200 --since=1h
  exit 0
fi

require_command docker

# v5.1 N2/G10: engine-v comes from the pi package pin — same extraction as
# scripts/build-instance-images.sh (single source of truth, never hardcode).
PACKAGE_JSON="$ROOT_DIR/eyot-instance-host/package.json"
ENGINE_V="$(python3 -c '
import json, sys
with open(sys.argv[1]) as f:
    pkg = json.load(f)
pin = pkg.get("dependencies", {}).get("@earendil-works/pi-coding-agent", "")
if not pin:
    sys.exit("package.json has no @earendil-works/pi-coding-agent pin")
print(pin)
' "$PACKAGE_JSON")"
log "engine-v = ${ENGINE_V} (pi package pin)"

# v5.1 N2/G8: the 1+5 instance image family. Instance Deployment image refs are
# resolved at runtime by the backend DeployService (_resolve_instance_image →
# {registry}/eyot-instance-{slug}:{engine-v}, registry env
# EYOT_INSTANCE_REGISTRY default localhost:5000), so the deploy script only
# preflights local presence of the six images. Keep the registry env in sync
# with both build-instance-images.sh and deploy_service.py.
REGISTRY="${EYOT_INSTANCE_REGISTRY:-}"
if [[ -z "$REGISTRY" ]]; then
  REGISTRY="$(kubectl get secret eyot-backend-secrets -n "$NS" \
    -o jsonpath='{.data.EYOT_INSTANCE_REGISTRY}' 2>/dev/null | base64 -d 2>/dev/null || true)"
fi
REGISTRY="${REGISTRY:-localhost:5000}"
INSTANCE_IMAGES=(
  "$REGISTRY/eyot-instance-base:${ENGINE_V}"
  "$REGISTRY/eyot-instance-fox:${ENGINE_V}"
  "$REGISTRY/eyot-instance-beaver:${ENGINE_V}"
  "$REGISTRY/eyot-instance-sparrow:${ENGINE_V}"
  "$REGISTRY/eyot-instance-coyote:${ENGINE_V}"
  "$REGISTRY/eyot-instance-lion:${ENGINE_V}"
)
MISSING=()
for image in eyot-backend:latest "${INSTANCE_IMAGES[@]}" eyot-portal:latest; do
  if ! docker images --format '{{.Repository}}:{{.Tag}}' | grep -qx "$image"; then
    MISSING+=("$image")
  fi
done
if (( ${#MISSING[@]} > 0 )); then
  err "Missing Docker images: ${MISSING[*]}"
  err "Build them locally before deploying, for example:"
  err "  docker build -t eyot-backend:latest ..."
  err "  ./scripts/build-instance-images.sh --push   # 1+5 family (base + 5 ancestors)"
  exit 2
fi
ok "All required Eyot images are present locally (backend/portal + instance 1+5)"

log "Ensuring namespace $NS exists"
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null

log "Applying PostgreSQL manifest"
kubectl apply -f "$MANIFEST_DIR/postgresql-deployment.yaml"

POSTGRES_USER="${POSTGRES_USER:-postgres}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-devpassword}"
POSTGRES_DB="${POSTGRES_DB:-eyot_dev}"
DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://postgres:devpassword@eyot-postgres:5432/eyot_dev}"
JWT_SECRET="${JWT_SECRET:-dev-secret-not-for-production-32-chars-min-OK}"
ENCRYPTION_KEY="${ENCRYPTION_KEY:-dev-encrypt-key-32-bytes-long-AAA}"
EYOT_K8S_DISABLED="${EYOT_K8S_DISABLED:-false}"
# v5.1 G8: registry images may be updated in place, so instance pods must
# always re-pull (Never was the old shared-daemon assumption).
EYOT_INSTANCE_IMAGE_PULL_POLICY="${EYOT_INSTANCE_IMAGE_PULL_POLICY:-Always}"
# Platform-only credential registry. Preserve it across idempotent deploys.
PROVIDER_CREDENTIAL_REFS_VALUE="${PROVIDER_CREDENTIAL_REFS:-}"
if [[ -z "$PROVIDER_CREDENTIAL_REFS_VALUE" ]]; then
  PROVIDER_CREDENTIAL_REFS_VALUE="$(kubectl get secret eyot-backend-secrets -n "$NS" \
    -o jsonpath='{.data.PROVIDER_CREDENTIAL_REFS}' 2>/dev/null | base64 -d 2>/dev/null || true)"
fi
if [[ -z "$PROVIDER_CREDENTIAL_REFS_VALUE" ]]; then
  PROVIDER_CREDENTIAL_REFS_VALUE='{}'
fi

# Preserve the explicitly enabled, post-conversion configuration mode across
# deployments. Fresh installations remain legacy until conversion is reviewed.
GENE_VERSIONS_VALUE="${EYOT_GENE_VERSIONS_ENABLED:-}"
if [[ -z "$GENE_VERSIONS_VALUE" ]]; then
  GENE_VERSIONS_VALUE="$(kubectl get secret eyot-backend-secrets -n "$NS" \
    -o jsonpath='{.data.EYOT_GENE_VERSIONS_ENABLED}' 2>/dev/null | base64 -d 2>/dev/null || true)"
fi
GENE_VERSIONS_VALUE="${GENE_VERSIONS_VALUE:-false}"
case "$GENE_VERSIONS_VALUE" in
  true|false) ;;
  *) err "EYOT_GENE_VERSIONS_ENABLED must be true or false"; exit 1 ;;
esac

apply_secret() {
  local name="$1"; shift
  kubectl create secret generic "$name" -n "$NS" "$@" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ok "Reconciled Secret $name (values are never printed)"
}

log "Ensuring deployment Secrets"
apply_secret eyot-postgres-secret \
  --from-literal=POSTGRES_USER="$POSTGRES_USER" \
  --from-literal=POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
  --from-literal=POSTGRES_DB="$POSTGRES_DB"

log "Waiting for PostgreSQL"
kubectl wait --for=condition=ready pod -l app=eyot-postgres -n "$NS" --timeout="${KUBECTL_TIMEOUT}s" || {
  err "PostgreSQL pod was not Ready within ${KUBECTL_TIMEOUT}s"; exit 3;
}

POSTGRES_POD="$(kubectl get pod -l app=eyot-postgres -n "$NS" -o jsonpath='{.items[0].metadata.name}')"
# The manifest's PVC may already be initialized with another database name.
# Create the configured database if it is absent; this is safe to repeat.
# NB: capture the full psql output first (no pipe into grep -q), because
# grep -q exits on the first match and SIGPIPEs psql, which under
# `set -o pipefail` makes the pipeline non-zero and spuriously triggers
# createdb even when the database already exists.
DB_PRESENT="$(kubectl exec -n "$NS" "$POSTGRES_POD" -- psql -U "$POSTGRES_USER" -d postgres \
  -v ON_ERROR_STOP=1 -tAc "SELECT 1 FROM pg_database WHERE datname = '$POSTGRES_DB'")"
if [[ "$DB_PRESENT" != "1" ]]; then
  kubectl exec -n "$NS" "$POSTGRES_POD" -- createdb -U "$POSTGRES_USER" "$POSTGRES_DB"
fi

apply_secret eyot-backend-secrets \
  --from-literal=DATABASE_URL="$DATABASE_URL" \
  --from-literal=JWT_SECRET="$JWT_SECRET" \
  --from-literal=ENCRYPTION_KEY="$ENCRYPTION_KEY" \
  --from-literal=EYOT_K8S_DISABLED="$EYOT_K8S_DISABLED" \
  --from-literal=EYOT_INSTANCE_REGISTRY="$REGISTRY" \
  --from-literal=EYOT_INSTANCE_IMAGE_PULL_POLICY="$EYOT_INSTANCE_IMAGE_PULL_POLICY" \
  --from-literal=EYOT_GENE_VERSIONS_ENABLED="$GENE_VERSIONS_VALUE" \
  --from-literal=PROVIDER_CREDENTIAL_REFS="$PROVIDER_CREDENTIAL_REFS_VALUE"

log "Applying backend RBAC + backend and portal manifests"
kubectl apply -f "$MANIFEST_DIR/backend-rbac.yaml"
kubectl apply -f "$MANIFEST_DIR/backend-deployment.yaml"
kubectl apply -f "$MANIFEST_DIR/portal-deployment.yaml"

# The image tag is fixed at `latest`, so `kubectl apply` does NOT create a new
# pod when the image was rebuilt with the same tag. Force a rollout so alembic
# and the smoke check always run against the NEW code, never the stale pod.
log "Forcing rollout of rebuilt image (fixed latest tag)"
kubectl rollout restart deployment/eyot-backend -n "$NS"
kubectl rollout restart deployment/eyot-portal -n "$NS"

log "Waiting for backend rollout (timeout ${KUBECTL_TIMEOUT}s)"
kubectl rollout status deployment/eyot-backend -n "$NS" --timeout="${KUBECTL_TIMEOUT}s" || {
  err "Backend pod was not Ready within ${KUBECTL_TIMEOUT}s"; exit 3;
}
log "Waiting for portal rollout (timeout ${KUBECTL_TIMEOUT}s)"
kubectl rollout status deployment/eyot-portal -n "$NS" --timeout="${KUBECTL_TIMEOUT}s" || {
  err "Portal pod was not Ready within ${KUBECTL_TIMEOUT}s"; exit 3;
}

log "Running alembic upgrade head"
# Re-fetch the pod name AFTER the rollout so it points at the NEW pod.
# NB: `kubectl get pod` default order is by name, and the OLD pod (smaller
# hash) sorts first while it is still terminating — that silently makes
# alembic run against the STALE image. Sort by creationTimestamp and take
# the newest Running pod instead (v5.2.1 T10 hit: alembic no-op'd on the old
# pod and the /health smoke check then died with exit 137 as the old pod
# was reaped mid-exec).
BACKEND_POD="$(kubectl get pod -l app=eyot-backend -n "$NS" --field-selector=status.phase=Running \
  --sort-by=.metadata.creationTimestamp -o jsonpath='{.items[-1:].metadata.name}')"
ALEMBIC_OK=0
for attempt in 1 2 3; do
  if kubectl exec -n "$NS" "$BACKEND_POD" -- uv run alembic upgrade head; then
    ALEMBIC_OK=1
    break
  fi
  err "Alembic migration failed (attempt $attempt/3); retrying in 5s"
  sleep 5
  # The pod may have been replaced mid-retry; re-resolve the current name.
  BACKEND_POD="$(kubectl get pod -l app=eyot-backend -n "$NS" --field-selector=status.phase=Running \
    --sort-by=.metadata.creationTimestamp -o jsonpath='{.items[-1:].metadata.name}')"
done
if (( ALEMBIC_OK != 1 )); then
  err "Alembic migration failed after 3 attempts"
  exit 4
fi

log "Running backend /health smoke check"
kubectl exec -n "$NS" "$BACKEND_POD" -- python -c \
  'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:4510/health", timeout=10).read().decode())'

printf '\n'
show_status
printf '%s\n' '=== secrets (names only) ==='
kubectl get secrets -n "$NS"
printf '\n'
ok "Deploy complete. Namespace $NS remains running for inspection."
printf '%s\n' "Tip: $0 --status | $0 --logs"
