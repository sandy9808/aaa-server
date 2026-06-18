#!/usr/bin/env bash
# Register radius-proxy pod IPs in Redis for APISIX sticky routing
set -euo pipefail

NAMESPACE="${NAMESPACE:-freeradius}"
REDIS_SVC="${REDIS_SVC:-radius-redis}"
BACKEND_APP="${BACKEND_APP:-radius-proxy}"

IPS=$(kubectl get pods -n "${NAMESPACE}" -l "app=${BACKEND_APP}" \
  -o jsonpath='{range .items[?(@.status.phase=="Running")]}{.status.podIP}{"\n"}{end}')

if [ -z "${IPS}" ]; then
  echo "[!] No running pods for app=${BACKEND_APP}"
  exit 1
fi

REDIS_POD=$(kubectl get pods -n "${NAMESPACE}" -l app=radius-redis \
  -o jsonpath='{.items[0].metadata.name}')

echo "[*] Registering backends in Redis:"
echo "${IPS}" | while read -r ip; do
  [ -n "${ip}" ] || continue
  kubectl exec -n "${NAMESPACE}" "${REDIS_POD}" -- \
    redis-cli SADD ip_list "${ip}"
  echo "  + ${ip}"
done

echo "[✓] Backend registry updated"