# RADIUS 500 TPS Multi-Cluster System Architecture

## Traffic Profile (from PCAP analysis)
- **Protocol**: RADIUS Accounting (UDP port 1813, IPv6)
- **Packet Types**: Accounting-Request (Code 4) / Accounting-Response (Code 5)
- **Status Types**: Start (~50%) and Stop (~50%)
- **Avg Packet Size**: ~562 bytes
- **Vendor-Specific**: Vendor ID 0x000028af (3GPP attributes)

## Architecture

```
                       ┌──────────────────────────────────────────────────────────┐
                       │                    APISIX Gateway                       │
  ┌──────────┐         │  ┌──────────────────────────────────────────────────┐   │
  │  TRex    │ UDP/1813│  │  Lua Plugin: radius-traffic-metrics             │   │
  │  500 PPS │────────▶│  │  • Counts every UDP packet (ngx.shared.DICT)    │   │
  │  (IPv6)  │         │  │  • Sliding-window PPS (1-sec buckets × 60s)     │   │
  └──────────┘         │  │  • Reads /cluster-registry/clusters.json        │   │
                       │  │  • Distributes replicas by weight               │   │
                       │  │  • Scales each cluster via K8s API + kubeconfig │   │
                       │  └──────────────────────────────────────────────────┘   │
                       │                                                        │
                       │  ┌─────────────────────────────────────────────┐        │
                       │  │  Lua Plugin: radius-metrics-endpoint        │        │
                       │  │  HTTP GET /radius/metrics → Prometheus fmt  │        │
                       │  │  Per-cluster: desired/current/errors        │        │
                       │  └─────────────────────────────────────────────┘        │
                       └────────────┬───────────────────────────┬───────────────┘
                                    │ Round-Robin               │ K8s API PATCH
                          ┌─────────▼─────────┐       ┌────────▼──────────┐
                          │  Cluster 1 (Local) │       │  Cluster 2 (Remote)│
                          │  FreeRADIUS Pods   │       │  FreeRADIUS Pods   │
                          │  3-10 replicas     │       │  2-8 replicas      │
                          └───────────────────┘       └────────────────────┘
                                                               │
                                                      ┌────────▼──────────┐
                                                      │  Cluster N...      │
                                                      │  (add kubeconfig)  │
                                                      └────────────────────┘
```

## Scaling: APISIX Lua Plugin (No KEDA)

All scaling is handled **directly by the APISIX Lua plugin**. No KEDA, no HPA.

| Step | What Happens |
|------|-------------|
| 1 | UDP packet hits APISIX stream proxy |
| 2 | Lua `preread()` increments per-second bucket counter |
| 3 | Lua `log()` calculates PPS over 60-second sliding window |
| 4 | Lua reads `clusters.json` to discover all clusters |
| 5 | Lua distributes desired replicas proportionally by weight |
| 6 | Lua calls K8s API PATCH on each cluster using its kubeconfig |
| 7 | 30-second cooldown prevents flapping |

### Scaling Formula
```
desired_per_cluster = ceil(current_pps / threshold_pps) × (cluster_weight / total_weight)
clamped to [min_replicas, max_replicas] per cluster
```

## Multi-Cluster Design

| Component | Cluster 1 (Primary) | Cluster 2+ (Remote) |
|-----------|--------------------|--------------------|
| APISIX Gateway | ✅ Runs here | ❌ Not needed |
| Lua Traffic Plugin | ✅ Counts + scales all | ✅ Scaled via K8s API |
| Prometheus | ✅ Observability (optional) | ❌ Not needed |
| Kubeconfig | In-cluster SA token | Mounted as Secret |

### Adding a New Cluster
```bash
# One command to add:
./add-cluster.sh cluster-3 /path/to/cluster3-kubeconfig.yaml https://[fd00::3]:6443 2 8

# Then add volume/mount in 05-apisix-deployment.yaml and restart:
kubectl -n radius-system rollout restart deployment/apisix
```

### Cluster Registry (clusters.json)
```json
{
  "clusters": [
    { "name": "cluster-1-primary", "use_in_cluster_auth": true, "min_replicas": 3, "max_replicas": 10 },
    { "name": "cluster-2-secondary", "kubeconfig_path": "/kubeconfigs/cluster-2/kubeconfig", "min_replicas": 2, "max_replicas": 8 }
  ],
  "global": { "scale_up_threshold_pps": 170, "window_seconds": 60 }
}
```

## Capacity Planning for 500 TPS

| Component | Instances | CPU | Memory | Rationale |
|-----------|-----------|-----|--------|-----------|
| APISIX Gateway | 2 (HA) | 1 core | 512Mi | UDP proxy + Lua plugins |
| FreeRADIUS Pods | 3-10 per cluster | 500m | 256Mi | ~170 TPS per pod |
| etcd (APISIX config) | 1 | 500m | 512Mi | Config store |
| Prometheus | 1 | 500m | 1Gi | Observability (optional) |
| TRex Generator | 1 | 2 cores | 2Gi | Load generation |

## Deployment Order
```bash
kubectl apply -f 01-namespace.yaml
kubectl apply -f 02-freeradius-configmap.yaml
kubectl apply -f 03-freeradius-deployment.yaml
kubectl apply -f 04-apisix-configmap.yaml
kubectl apply -f 09-apisix-lua-plugins.yaml       # Lua plugins ConfigMap
kubectl apply -f 10-apisix-scaler-rbac.yaml        # RBAC for K8s API scaling
kubectl apply -f 11-cluster-registry.yaml          # Cluster registry + kubeconfig secrets
kubectl apply -f 05-apisix-deployment.yaml         # Mounts plugins + kubeconfigs
kubectl apply -f 07-prometheus.yaml                # Observability (optional)
bash          06-register-apisix-routes.sh         # Enable plugins on routes
```

## File Inventory

| File | Purpose |
|------|---------|
| `k8s/01-namespace.yaml` | Namespace |
| `k8s/02-freeradius-configmap.yaml` | FreeRADIUS config (IPv6) |
| `k8s/03-freeradius-deployment.yaml` | FreeRADIUS + exporter |
| `k8s/04-apisix-configmap.yaml` | APISIX config + plugin registration |
| `k8s/05-apisix-deployment.yaml` | APISIX + etcd + kubeconfig mounts |
| `k8s/06-register-apisix-routes.sh` | Register routes with Lua plugins |
| `k8s/07-prometheus.yaml` | Prometheus (observability, optional) |
| `k8s/09-apisix-lua-plugins.yaml` | Lua plugins ConfigMap |
| `k8s/10-apisix-scaler-rbac.yaml` | RBAC for K8s API scaling |
| `k8s/11-cluster-registry.yaml` | Cluster list + kubeconfig Secrets |
| `add-cluster.sh` | Add a new cluster |
| `remove-cluster.sh` | Remove a cluster |
| `list-clusters.sh` | Show all clusters + status |
| `deploy.sh` | One-click deployment |
| `trex/` | TRex load generation profiles |
