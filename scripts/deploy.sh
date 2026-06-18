#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${NAMESPACE:-freeradius}"  # keep in sync with helm/radius-apisix/values.yaml namespace
SA="${SA:-freeradius-sa}"
CHART_DIR="$(cd "$(dirname "$0")/../helm/radius-apisix" && pwd)"

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${NAMESPACE}"
kubectl get serviceaccount "${SA}" -n "${NAMESPACE}" >/dev/null 2>&1 || \
  kubectl create serviceaccount "${SA}" -n "${NAMESPACE}"

helm upgrade --install radius "${CHART_DIR}" -n "${NAMESPACE}" \
  --set namespace="${NAMESPACE}" \
  --set serviceAccount.name="${SA}" \
  --wait --timeout 10m

echo ""
echo "Grafana: kubectl port-forward -n ${NAMESPACE} svc/radius-apisix-grafana 3000:3000"
echo "TRex:    python3 trex/trex_radius_runner.py --profile-file trex/pcap_profile.json --pps 500"