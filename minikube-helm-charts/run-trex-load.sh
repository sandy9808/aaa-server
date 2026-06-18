#!/usr/bin/env bash
# Deploy TRex load pod (trexcisco/trex + radload.py STL → APISIX :1813).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAMESPACE="${NAMESPACE:-freeradius}"
PPS="${PPS:-50}"
DURATION="${DURATION:-120}"
TARGET="${TARGET:-apisix-radius-lb.${NAMESPACE}.svc.cluster.local}"
TREX_IMAGE="${TREX_IMAGE:-trexcisco/trex:latest}"

if ! kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1; then
  echo "[!] Namespace ${NAMESPACE} not found. Run ./minikube-helm-charts/deploy.sh first." >&2
  exit 1
fi

if minikube status >/dev/null 2>&1; then
  echo "[*] Pulling ${TREX_IMAGE} (may take a few minutes on first run)..."
  docker pull "${TREX_IMAGE}"
  echo "[*] Loading ${TREX_IMAGE} into minikube..."
  minikube image load "${TREX_IMAGE}"
fi

echo "[*] Creating trex-radload ConfigMap..."
kubectl create configmap trex-radload -n "${NAMESPACE}" \
  --from-file=radload.py="${ROOT}/trex/radload.py" \
  --from-file=trex_cfg.minikube.yaml="${ROOT}/trex/trex_cfg.minikube.yaml" \
  --from-file=trex-entrypoint.sh="${ROOT}/minikube-helm-charts/trex-entrypoint.sh" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl delete pod trex-radius-load -n "${NAMESPACE}" --ignore-not-found

echo "[*] Starting trex-radius-load pod (image=${TREX_IMAGE}, target=${TARGET}, pps=${PPS}, duration=${DURATION}s)..."
sed -e "s|apisix-radius-lb.freeradius.svc.cluster.local|${TARGET}|g" \
    -e "s|value: \"50\"|value: \"${PPS}\"|" \
    -e "s|value: \"120\"|value: \"${DURATION}\"|" \
    -e "s|trexcisco/trex:latest|${TREX_IMAGE}|" \
    "${ROOT}/minikube-helm-charts/trex-pod.yaml" | kubectl apply -f -

echo ""
echo "Follow logs:"
echo "  kubectl logs -n ${NAMESPACE} trex-radius-load -f"
echo ""
echo "Verify Kafka consumers:"
echo "  kubectl logs -n ${NAMESPACE} -l app=ather-motors-data --tail=10"
echo "  kubectl logs -n ${NAMESPACE} -l app=ola-electric-data --tail=10"