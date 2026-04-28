#!/bin/bash
# ══════════════════════════════════════════════════════════════
# Remove a cluster from the RADIUS multi-cluster scaling system
# ══════════════════════════════════════════════════════════════
#
# Usage:
#   ./remove-cluster.sh <cluster-name>
#
# Example:
#   ./remove-cluster.sh cluster-3
# ══════════════════════════════════════════════════════════════
set -euo pipefail

NAMESPACE="radius-system"
CLUSTER_NAME="${1:?Usage: $0 <cluster-name>}"
SECRET_NAME="kubeconfig-${CLUSTER_NAME}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Remove Cluster from RADIUS System              ║"
echo "╚══════════════════════════════════════════════════╝"
echo ""
echo "  Removing: ${CLUSTER_NAME}"
echo ""

# ── Step 1: Remove from cluster-registry ──
echo "▶ [1/3] Updating cluster-registry..."
CURRENT_JSON=$(kubectl -n "${NAMESPACE}" get configmap cluster-registry \
    -o jsonpath='{.data.clusters\.json}')

UPDATED_JSON=$(echo "${CURRENT_JSON}" | python3 -c "
import json, sys
data = json.load(sys.stdin)
data['clusters'] = [c for c in data['clusters'] if c['name'] != '${CLUSTER_NAME}']
print(json.dumps(data, indent=2))
")

kubectl -n "${NAMESPACE}" create configmap cluster-registry \
    --from-literal="clusters.json=${UPDATED_JSON}" \
    --dry-run=client -o yaml | kubectl apply -f -
echo "   ✅ Registry updated"

# ── Step 2: Delete kubeconfig Secret ──
echo "▶ [2/3] Deleting kubeconfig Secret: ${SECRET_NAME}"
kubectl -n "${NAMESPACE}" delete secret "${SECRET_NAME}" --ignore-not-found
echo "   ✅ Secret deleted"

# ── Step 3: Instructions ──
echo ""
echo "▶ [3/3] Manual steps:"
echo "   Remove the volume + volumeMount for '${CLUSTER_NAME}' from"
echo "   k8s/05-apisix-deployment.yaml, then restart APISIX:"
echo ""
echo "     kubectl -n ${NAMESPACE} rollout restart deployment/apisix"
echo ""
echo "═══════════════════════════════════════════════════"
echo "✅ Cluster '${CLUSTER_NAME}' removed"
echo "═══════════════════════════════════════════════════"
echo ""

echo "Remaining clusters:"
echo "${UPDATED_JSON}" | python3 -m json.tool
