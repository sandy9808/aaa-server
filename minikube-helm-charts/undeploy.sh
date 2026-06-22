#!/usr/bin/env bash
# Clean teardown — helm uninstall (same as prod workflow).
set -euo pipefail

NAMESPACE="${NAMESPACE:-freeradius}"
RELEASE="${RELEASE:-radius}"

echo "[*] helm uninstall ${RELEASE} -n ${NAMESPACE} (if installed)..."
helm uninstall "${RELEASE}" -n "${NAMESPACE}" 2>/dev/null || true

# Legacy TRex / ephemeral kubectl run leftovers
kubectl delete deployment trex-radius-load -n "${NAMESPACE}" --ignore-not-found
kubectl delete job radius-load -n "${NAMESPACE}" --ignore-not-found
kubectl delete configmap trex-cfg -n "${NAMESPACE}" --ignore-not-found

for pod in $(kubectl get pods -n "${NAMESPACE}" -o jsonpath='{.items[*].metadata.name}' 2>/dev/null); do
  case "${pod}" in
    radtest*|radone*)
      kubectl delete pod "${pod}" -n "${NAMESPACE}" --ignore-not-found --force --grace-period=0 2>/dev/null || true
      ;;
  esac
done

echo ""
kubectl get pods -n "${NAMESPACE}" 2>/dev/null || echo "(namespace empty)"
echo ""
echo "Remove namespace: kubectl delete namespace ${NAMESPACE}"