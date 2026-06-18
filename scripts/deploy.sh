#!/usr/bin/env bash
# Deploy full RADIUS AAA stack with observability
set -euo pipefail

NAMESPACE="${NAMESPACE:-freeradius}"
SA="${SA:-freeradius-sa}"
CHART_DIR="$(cd "$(dirname "$0")/../helm/radius-apisix" && pwd)"
PROM_URL="${PROM_URL:-https://thanos-querier.openshift-monitoring.svc.cluster.local:9091}"

echo "=== RADIUS AAA Deployment ==="
echo "Namespace: ${NAMESPACE}"
echo "Chart:     ${CHART_DIR}"

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || \
  kubectl create namespace "${NAMESPACE}"

kubectl get serviceaccount "${SA}" -n "${NAMESPACE}" >/dev/null 2>&1 || \
  kubectl create serviceaccount "${SA}" -n "${NAMESPACE}"

helm upgrade --install radius "${CHART_DIR}" -n "${NAMESPACE}" \
  --set serviceAccount.name="${SA}" \
  --set grafana.prometheusUrl="${PROM_URL}" \
  --set apisix.replicas=2 \
  --set apisix.scaling.enabled=true \
  --set freeradius.stack.proxy.replicas=2 \
  --set kafka.enabled=true \
  --set redis.enabled=true \
  --wait --timeout 10m

echo ""
echo "=== Post-deploy checks ==="
kubectl -n "${NAMESPACE}" get pods -o wide
kubectl -n "${NAMESPACE}" get svc apisix-radius-lb radius-proxy-lb 2>/dev/null || true

echo ""
echo "=== Grafana access ==="
echo "kubectl port-forward -n ${NAMESPACE} svc/radius-apisix-grafana 3000:3000"
echo "open http://localhost:3000  (admin / admin)"
echo ""
echo "=== TRex load test (on indrahost) ==="
echo "python3 trex/trex_radius_runner.py --profile-file trex/pcap_profile.json --pps 500 --duration 300"