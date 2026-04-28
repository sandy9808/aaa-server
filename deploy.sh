#!/bin/bash
# ══════════════════════════════════════════════════════════════
# Deploy RADIUS 500 TPS Multi-Cluster System
# ══════════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
K8S_DIR="${SCRIPT_DIR}/k8s"

echo "╔══════════════════════════════════════════════════╗"
echo "║  RADIUS 500 TPS - Multi-Cluster Deployment      ║"
echo "╚══════════════════════════════════════════════════╝"

# ── Step 1: Namespace ──
echo ""
echo "▶ [1/8] Creating namespace..."
kubectl apply -f "${K8S_DIR}/01-namespace.yaml"

# ── Step 2: FreeRADIUS Config ──
echo "▶ [2/8] Deploying FreeRADIUS config..."
kubectl apply -f "${K8S_DIR}/02-freeradius-configmap.yaml"

# ── Step 3: FreeRADIUS Deployment ──
echo "▶ [3/8] Deploying FreeRADIUS pods (initial: 3 replicas)..."
kubectl apply -f "${K8S_DIR}/03-freeradius-deployment.yaml"

# ── Step 4: APISIX Config ──
echo "▶ [4/8] Deploying APISIX config..."
kubectl apply -f "${K8S_DIR}/04-apisix-configmap.yaml"

# ── Step 5: Lua Plugins + Cluster Registry + RBAC ──
echo "▶ [5/8] Deploying Lua plugins, cluster registry, and RBAC..."
kubectl apply -f "${K8S_DIR}/09-apisix-lua-plugins.yaml"
kubectl apply -f "${K8S_DIR}/10-apisix-scaler-rbac.yaml"
kubectl apply -f "${K8S_DIR}/11-cluster-registry.yaml"

# ── Step 6: APISIX Deployment (mounts plugins + kubeconfigs) ──
echo "▶ [6/8] Deploying APISIX gateway..."
kubectl apply -f "${K8S_DIR}/05-apisix-deployment.yaml"

# ── Step 7: Prometheus ──
echo "▶ [7/8] Deploying Prometheus..."
kubectl apply -f "${K8S_DIR}/07-prometheus.yaml"

# ── Wait for pods ──
echo ""
echo "⏳ Waiting for APISIX pods to be ready..."
kubectl -n radius-system wait --for=condition=ready pod -l app=apisix --timeout=120s || true

echo "⏳ Waiting for FreeRADIUS pods to be ready..."
kubectl -n radius-system wait --for=condition=ready pod -l app=freeradius --timeout=120s || true

# ── Step 8: Register APISIX routes ──
echo "▶ [8/8] Registering APISIX stream routes (with Lua plugins)..."
kubectl -n radius-system port-forward svc/apisix-gateway 9180:9180 &
PF_PID=$!
sleep 3

APISIX_ADMIN="http://[::1]:9180"
API_KEY="radius-admin-key-2024"

# Register upstream
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/upstreams/1" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "type": "roundrobin",
    "nodes": {
      "freeradius-acct.radius-system.svc.cluster.local:1813": 1
    },
    "scheme": "udp",
    "timeout": {"connect": 2, "send": 2, "read": 5}
  }' > /dev/null

# Register stream route WITH Lua plugin
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/stream_routes/1" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "server_port": 1813,
    "upstream_id": "1",
    "plugins": {
      "radius-traffic-metrics": {
        "window_seconds": 60,
        "scale_up_threshold": 170,
        "min_replicas": 3,
        "max_replicas": 10
      }
    }
  }' > /dev/null

# Register HTTP metrics endpoint
curl -s -X PUT "${APISIX_ADMIN}/apisix/admin/routes/radius-metrics" \
  -H "X-API-KEY: ${API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "uri": "/radius/metrics",
    "plugins": {
      "radius-metrics-endpoint": {}
    }
  }' > /dev/null

kill $PF_PID 2>/dev/null || true

echo ""
echo "═══════════════════════════════════════════════════"
echo "✅ Multi-cluster deployment complete!"
echo "═══════════════════════════════════════════════════"
echo ""
echo "  APISIX LB Service:"
kubectl -n radius-system get svc apisix-gateway -o wide 2>/dev/null || echo "  (pending)"
echo ""
echo "  FreeRADIUS Pods:"
kubectl -n radius-system get pods -l app=freeradius 2>/dev/null || echo "  (pending)"
echo ""
echo "  Registered Clusters:"
kubectl -n radius-system get configmap cluster-registry \
    -o jsonpath='{.data.clusters\.json}' 2>/dev/null | \
    python3 -c "import json,sys; [print(f'    - {c[\"name\"]} ({c[\"api_server\"]})') for c in json.load(sys.stdin)['clusters']]" 2>/dev/null \
    || echo "    (none)"
echo ""
echo "▶ Next steps:"
echo "  1. Add cluster kubeconfigs:"
echo "     ./add-cluster.sh cluster-3 /path/to/kubeconfig.yaml"
echo "  2. List clusters:  ./list-clusters.sh"
echo "  3. Get APISIX IP:  kubectl -n radius-system get svc apisix-gateway"
echo "  4. Start TRex:     sudo ./t-rex-64 -i -c 2"
echo "  5. Run load test:  python3 trex/trex_radius_runner.py --server <TREX_IP> --target <APISIX_IP> --pps 500"
echo "  6. View metrics:   curl http://<APISIX_IP>:9180/radius/metrics"
