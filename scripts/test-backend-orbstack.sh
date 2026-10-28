#!/usr/bin/env bash
# Integration tests against isolated, disposable PostgreSQL on orbstack.
# Set EYOT_TEST_ALLOW_DROP=1 only after authorizing session-owned DB cleanup.
set -euo pipefail
if [[ "${1:-}" == "--allow-owned-db-drop" ]]; then
  export EYOT_TEST_ALLOW_DROP=1
  shift
fi
TASK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_NS="${EYOT_TEST_NAMESPACE:-eyot-boundary-test-055}"
case "$TEST_NS" in
  eyot-boundary-test-055) TEST_MANIFEST="test-postgresql.yaml" ;;
  eyot-execution-test-056) TEST_MANIFEST="execution-test-postgresql.yaml" ;;
  eyot-gene-test-057) TEST_MANIFEST="gene-test-postgresql.yaml" ;;
  eyot-lifecycle-test-059) TEST_MANIFEST="lifecycle-test-postgresql.yaml" ;;
  *) printf "%s\n" "Unregistered test namespace" >&2; exit 1 ;;
esac
if [[ "$(kubectl config current-context)" != "orbstack" ]]; then
  printf '%s\n' 'Refusing tests outside the orbstack context' >&2
  exit 1
fi
kubectl --context=orbstack apply -f "$TASK_ROOT/eyot-artifacts/k8s/$TEST_MANIFEST"
kubectl --context=orbstack -n "$TEST_NS" rollout status deployment/postgres --timeout=120s
TEST_FORWARD_LOG="$(mktemp -t eyot-test-forward)"
kubectl --context=orbstack -n "$TEST_NS" port-forward svc/postgres :5432 --address=127.0.0.1 >"$TEST_FORWARD_LOG" 2>&1 &
TEST_FORWARD_PID=$!
trap 'kill "$TEST_FORWARD_PID" 2>/dev/null || true' EXIT
for attempt in {1..100}; do
  if ! kill -0 "$TEST_FORWARD_PID" 2>/dev/null; then
    cat "$TEST_FORWARD_LOG" >&2
    exit 1
  fi
  TEST_PORT="$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\).*/\1/p' "$TEST_FORWARD_LOG" | head -1)"
  [[ -n "$TEST_PORT" ]] && break
  sleep 0.1
done
[[ -n "${TEST_PORT:-}" ]] || { printf '%s\n' 'PostgreSQL port-forward timed out' >&2; exit 1; }
export EYOT_TEST_ADMIN_DSN="postgresql://eyot_test_admin:isolated-test-only@127.0.0.1:${TEST_PORT}/postgres"
export EYOT_TEST_FAILURE_LOG="${EYOT_TEST_FAILURE_LOG:-/tmp/eyot-055-failures-${TEST_FORWARD_PID}.log}"
printf 'Failure details: %s\n' "$EYOT_TEST_FAILURE_LOG"
cd "$TASK_ROOT/eyot-backend"
if [[ "${1:-}" == "--migration" ]]; then
  shift
  PYTHONPATH="$TASK_ROOT/eyot-backend" .venv/bin/python "$TASK_ROOT/scripts/generate-migration.py" "$1"
  exit
fi
.venv/bin/python -m pytest "$@"
