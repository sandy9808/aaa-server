#!/usr/bin/env bash
# Deploy radius-apisix to local minikube using validated overrides.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAMESPACE="${NAMESPACE:-freeradius}"
SA="${SA:-freeradius-sa}"
CHART="${ROOT}/helm/radius-apisix"
VALUES="${ROOT}/minikube-helm-charts/values.yaml"

if ! minikube status >/dev/null 2>&1; then
  echo "[*] Starting minikube..."
  minikube start --driver=docker
fi

"${ROOT}/minikube-helm-charts/build-images.sh"

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${NAMESPACE}"
kubectl get serviceaccount "${SA}" -n "${NAMESPACE}" >/dev/null 2>&1 || \
  kubectl create serviceaccount "${SA}" -n "${NAMESPACE}"

helm upgrade --install radius "${CHART}" -n "${NAMESPACE}" \
  -f "${VALUES}" \
  --set namespace="${NAMESPACE}" \
  --set serviceAccount.name="${SA}" \
  --timeout 10m

echo ""
kubectl get pods -n "${NAMESPACE}"
echo ""
echo "E2E smoke test (radclient -> radius-proxy -> Kafka -> Ather consumer):"
echo "  kubectl run radtest -n ${NAMESPACE} --rm -i --restart=Never \\"
echo "    --image=freeradius/freeradius-server:latest --image-pull-policy=IfNotPresent -- \\"
echo "    sh -c 'echo \"User-Name=test, Acct-Status-Type=Start, Called-Station-Id=Ather.Motors, Acct-Session-Id=smoke-1, NAS-IP-Address=127.0.0.1\" | radclient radius-proxy.${NAMESPACE}.svc.cluster.local:1813 acct testing123'"
echo ""
echo "Check consumer: kubectl logs -n ${NAMESPACE} -l app=ather-motors-data --tail=5"
echo ""
echo "TRex load pod (radload.py → APISIX LB → radius-proxy → Kafka):"
echo "  ./minikube-helm-charts/run-trex-load.sh"
echo "  PPS=100 DURATION=300 ./minikube-helm-charts/run-trex-load.sh"