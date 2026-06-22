#!/usr/bin/env bash
# Exec radclient burst into helm-managed radius-load Deployment (prod or minikube).
set -euo pipefail

NAMESPACE="${NAMESPACE:-freeradius}"
PPS="${PPS:-10}"
REPEAT="${REPEAT:-5}"

if ! kubectl get deployment radius-load -n "${NAMESPACE}" >/dev/null 2>&1; then
  echo "[!] radius-load Deployment not found. Enable loadGenerator.enabled in values and redeploy:" >&2
  echo "    ./scripts/deploy.sh" >&2
  exit 1
fi

kubectl exec -n "${NAMESPACE}" deploy/radius-load -- \
  env PPS="${PPS}" REPEAT="${REPEAT}" /opt/radius-load/run-load.sh

echo ""
echo "Verify logs along the pipeline:"
echo "  kubectl logs -n ${NAMESPACE} deploy/apisix-radius-lb --tail=30"
echo "  kubectl logs -n ${NAMESPACE} deploy/aaa-server --tail=30"
echo "  kubectl logs -n ${NAMESPACE} deploy/kafka-broker --tail=20"
echo "  kubectl logs -n ${NAMESPACE} -l app=ola-electric-data --tail=15"
echo "  kubectl logs -n ${NAMESPACE} -l app=ather-motors-data --tail=15"
echo "  kubectl logs -n ${NAMESPACE} -l app=jiociot2-data --tail=15"