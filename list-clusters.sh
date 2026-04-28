#!/bin/bash
# ══════════════════════════════════════════════════════════════
# List all registered clusters and their scaling status
# ══════════════════════════════════════════════════════════════
set -euo pipefail

NAMESPACE="radius-system"

echo "╔══════════════════════════════════════════════════╗"
echo "║  RADIUS Multi-Cluster Registry                  ║"
echo "╚══════════════════════════════════════════════════╝"
echo ""

# Get registry
REGISTRY=$(kubectl -n "${NAMESPACE}" get configmap cluster-registry \
    -o jsonpath='{.data.clusters\.json}' 2>/dev/null)

if [ -z "${REGISTRY}" ]; then
    echo "❌ No cluster registry found. Deploy 11-cluster-registry.yaml first."
    exit 1
fi

# Print table
echo "${REGISTRY}" | python3 -c "
import json, sys

data = json.load(sys.stdin)
clusters = data.get('clusters', [])
g = data.get('global', {})

print(f'  Global Settings:')
print(f'    Threshold PPS:  {g.get(\"scale_up_threshold_pps\", \"?\")} per pod')
print(f'    Window:         {g.get(\"window_seconds\", \"?\")}s')
print(f'    Cooldown:       {g.get(\"scale_cooldown_seconds\", \"?\")}s')
print(f'    Target PPS:     {g.get(\"total_target_pps\", \"?\")}')
print()

fmt = '  {:<25s} {:<45s} {:<10s} {:<10s} {:<8s} {:<8s}'
print(fmt.format('CLUSTER', 'API SERVER', 'NAMESPACE', 'DEPLOYMENT', 'MIN', 'MAX'))
print('  ' + '─' * 110)

for c in clusters:
    auth = 'in-cluster' if c.get('use_in_cluster_auth') else c.get('kubeconfig_path', '?')
    print(fmt.format(
        c['name'],
        c.get('api_server', '?')[:44],
        c.get('namespace', 'radius-system'),
        c.get('deployment', 'freeradius'),
        str(c.get('min_replicas', 2)),
        str(c.get('max_replicas', 10)),
    ))
    print(f'    Auth: {auth}')

print()
print(f'  Total clusters: {len(clusters)}')
"

echo ""

# ── Show kubeconfig Secrets ──
echo "  Kubeconfig Secrets:"
kubectl -n "${NAMESPACE}" get secrets -l '!kubernetes.io/service-account-token' \
    --field-selector type=Opaque \
    -o custom-columns="NAME:.metadata.name,CREATED:.metadata.creationTimestamp" 2>/dev/null \
    | grep kubeconfig || echo "    (none)"
echo ""

# ── Try to get live metrics ──
echo "  Live Metrics (from /radius/metrics):"
APISIX_POD=$(kubectl -n "${NAMESPACE}" get pods -l app=apisix -o name 2>/dev/null | head -1)
if [ -n "${APISIX_POD}" ]; then
    kubectl -n "${NAMESPACE}" exec "${APISIX_POD}" -- \
        curl -s http://[::1]:9180/radius/metrics 2>/dev/null \
        | grep -E "^radius_(packets_per_second|cluster_)" || echo "    (APISIX not ready or plugin not loaded)"
else
    echo "    (no APISIX pod found)"
fi
