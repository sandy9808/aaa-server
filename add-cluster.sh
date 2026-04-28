#!/bin/bash
# ══════════════════════════════════════════════════════════════
# Add a new cluster to the RADIUS multi-cluster scaling system
# ══════════════════════════════════════════════════════════════
#
# Usage:
#   ./add-cluster.sh <cluster-name> <kubeconfig-path> [api-server-url] [min-replicas] [max-replicas]
#
# Example:
#   ./add-cluster.sh cluster-3 ~/.kube/cluster3.yaml https://[fd00:k8s::3]:6443 2 8
#
# What this script does:
#   1. Creates a K8s Secret from the kubeconfig file
#   2. Updates the cluster-registry ConfigMap with the new cluster
#   3. Prints instructions for updating the APISIX deployment
# ══════════════════════════════════════════════════════════════
set -euo pipefail

NAMESPACE="radius-system"

# ── Parse arguments ──
CLUSTER_NAME="${1:?Usage: $0 <cluster-name> <kubeconfig-path> [api-server] [min-replicas] [max-replicas]}"
KUBECONFIG_PATH="${2:?Usage: $0 <cluster-name> <kubeconfig-path> [api-server] [min-replicas] [max-replicas]}"
API_SERVER="${3:-}"
MIN_REPLICAS="${4:-2}"
MAX_REPLICAS="${5:-8}"

# Validate kubeconfig exists
if [ ! -f "${KUBECONFIG_PATH}" ]; then
    echo "❌ Kubeconfig not found: ${KUBECONFIG_PATH}"
    exit 1
fi

# Extract API server from kubeconfig if not provided
if [ -z "${API_SERVER}" ]; then
    API_SERVER=$(grep -m1 "server:" "${KUBECONFIG_PATH}" | awk '{print $2}' | tr -d '"')
    if [ -z "${API_SERVER}" ]; then
        echo "❌ Cannot extract API server from kubeconfig. Pass it as 3rd argument."
        exit 1
    fi
fi

SECRET_NAME="kubeconfig-${CLUSTER_NAME}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Add Cluster to RADIUS Multi-Cluster System     ║"
echo "╚══════════════════════════════════════════════════╝"
echo ""
echo "  Cluster:     ${CLUSTER_NAME}"
echo "  API Server:  ${API_SERVER}"
echo "  Kubeconfig:  ${KUBECONFIG_PATH}"
echo "  Min/Max:     ${MIN_REPLICAS}/${MAX_REPLICAS}"
echo ""

# ── Step 1: Create kubeconfig Secret ──
echo "▶ [1/3] Creating kubeconfig Secret: ${SECRET_NAME}"
kubectl -n "${NAMESPACE}" create secret generic "${SECRET_NAME}" \
    --from-file=kubeconfig="${KUBECONFIG_PATH}" \
    --dry-run=client -o yaml | kubectl apply -f -
echo "   ✅ Secret created"

# ── Step 2: Update cluster-registry ConfigMap ──
echo "▶ [2/3] Updating cluster-registry ConfigMap..."

# Get current clusters.json
CURRENT_JSON=$(kubectl -n "${NAMESPACE}" get configmap cluster-registry \
    -o jsonpath='{.data.clusters\.json}' 2>/dev/null || echo '{"clusters":[],"global":{"scale_up_threshold_pps":170,"window_seconds":60,"scale_cooldown_seconds":30,"total_target_pps":500}}')

# Check if cluster already exists
if echo "${CURRENT_JSON}" | python3 -c "
import json, sys
data = json.load(sys.stdin)
names = [c['name'] for c in data.get('clusters', [])]
sys.exit(0 if '${CLUSTER_NAME}' in names else 1)
" 2>/dev/null; then
    echo "   ⚠️  Cluster '${CLUSTER_NAME}' already in registry, updating..."
    UPDATED_JSON=$(echo "${CURRENT_JSON}" | python3 -c "
import json, sys
data = json.load(sys.stdin)
for c in data['clusters']:
    if c['name'] == '${CLUSTER_NAME}':
        c['api_server'] = '${API_SERVER}'
        c['kubeconfig_path'] = '/kubeconfigs/${CLUSTER_NAME}/kubeconfig'
        c['min_replicas'] = ${MIN_REPLICAS}
        c['max_replicas'] = ${MAX_REPLICAS}
print(json.dumps(data, indent=2))
")
else
    echo "   Adding new cluster entry..."
    UPDATED_JSON=$(echo "${CURRENT_JSON}" | python3 -c "
import json, sys
data = json.load(sys.stdin)
data['clusters'].append({
    'name': '${CLUSTER_NAME}',
    'api_server': '${API_SERVER}',
    'kubeconfig_path': '/kubeconfigs/${CLUSTER_NAME}/kubeconfig',
    'use_in_cluster_auth': False,
    'namespace': 'radius-system',
    'deployment': 'freeradius',
    'min_replicas': ${MIN_REPLICAS},
    'max_replicas': ${MAX_REPLICAS},
    'weight': 1
})
print(json.dumps(data, indent=2))
")
fi

# Apply updated ConfigMap
kubectl -n "${NAMESPACE}" create configmap cluster-registry \
    --from-literal="clusters.json=${UPDATED_JSON}" \
    --dry-run=client -o yaml | kubectl apply -f -
echo "   ✅ Registry updated"

# ── Step 3: Instructions ──
echo ""
echo "▶ [3/3] Manual steps required:"
echo ""
echo "   You need to add the volume + volumeMount to the APISIX deployment."
echo "   Add these to k8s/05-apisix-deployment.yaml:"
echo ""
echo "   In spec.template.spec.containers[0].volumeMounts:"
echo "     - name: kubeconfig-${CLUSTER_NAME}"
echo "       mountPath: /kubeconfigs/${CLUSTER_NAME}"
echo "       readOnly: true"
echo ""
echo "   In spec.template.spec.volumes:"
echo "     - name: kubeconfig-${CLUSTER_NAME}"
echo "       secret:"
echo "         secretName: kubeconfig-${CLUSTER_NAME}"
echo "         optional: true"
echo ""
echo "   Then restart APISIX:"
echo "     kubectl -n ${NAMESPACE} rollout restart deployment/apisix"
echo ""
echo "═══════════════════════════════════════════════════"
echo "✅ Cluster '${CLUSTER_NAME}' added to registry!"
echo "═══════════════════════════════════════════════════"
echo ""

# ── Show current registry ──
echo "Current cluster registry:"
kubectl -n "${NAMESPACE}" get configmap cluster-registry \
    -o jsonpath='{.data.clusters\.json}' | python3 -m json.tool
