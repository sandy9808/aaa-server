#!/usr/bin/env bash
# Fresh minikube deploy via umbrella chart (helm uninstall + install).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CHART_DIR="${ROOT}/minikube-helm-charts"
NAMESPACE="${NAMESPACE:-freeradius}"
SA="${SA:-freeradius-sa}"
RELEASE="${RELEASE:-radius}"
VALUES="${CHART_DIR}/values.yaml"

if ! minikube status >/dev/null 2>&1; then
  echo "[*] Starting minikube..."
  minikube start --driver=docker
fi

echo "[*] Clean uninstall..."
"${CHART_DIR}/undeploy.sh"

"${CHART_DIR}/build-images.sh"

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${NAMESPACE}"
kubectl get serviceaccount "${SA}" -n "${NAMESPACE}" >/dev/null 2>&1 || \
  kubectl create serviceaccount "${SA}" -n "${NAMESPACE}"

echo "[*] helm dependency update..."
helm dependency update "${CHART_DIR}"

echo "[*] helm install ${RELEASE} (radius-minikube umbrella)..."
POSTGRES_SETS=""
if [ "${POSTGRES:-}" = "1" ] || [ "${POSTGRES_ENABLED:-}" = "true" ]; then
  echo "[*] Enabling Postgres Data Warehouse for this deploy"
  POSTGRES_SETS="--set radius-apisix.postgres.enabled=true --set radius-apisix.postgres.warehouse.enabled=true"
fi

helm upgrade --install "${RELEASE}" "${CHART_DIR}" -n "${NAMESPACE}" \
  -f "${VALUES}" \
  --set radius-apisix.namespace="${NAMESPACE}" \
  --set radius-apisix.serviceAccount.name="${SA}" \
  ${POSTGRES_SETS} \
  --timeout 10m

echo ""
echo "[✓] Helm-managed pods in ${NAMESPACE}:"
kubectl get pods -n "${NAMESPACE}"

echo ""
echo "Trigger radclient load (radius-load Deployment sleeps; exec on demand):"
echo "  ./minikube-helm-charts/run-radius-load.sh"
echo "  PPS=20 REPEAT=10 ./minikube-helm-charts/run-radius-load.sh"
echo ""
echo "Logs:"
echo "  kubectl logs -n ${NAMESPACE} deploy/aaa-server -f"
echo "  kubectl logs -n ${NAMESPACE} deploy/apisix-radius-lb -f"
echo "  kubectl logs -n ${NAMESPACE} deploy/radius-load -f"
if [ "${POSTGRES:-}" = "1" ] || [ "${POSTGRES_ENABLED:-}" = "true" ]; then
  echo "Postgres DW:"
  echo "  kubectl logs -n ${NAMESPACE} deploy/warehouse-writer -f"
  echo "  kubectl exec -it statefulset/postgres -n ${NAMESPACE} -- psql -U radiusdw -d radius_accounting"
fi
echo ""
echo "Teardown: ./minikube-helm-charts/undeploy.sh"
echo ""
echo "To enable DW on next run: POSTGRES=1 ./minikube-helm-charts/deploy.sh"