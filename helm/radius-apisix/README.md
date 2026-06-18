# Helm chart: APISIX RADIUS UDP load balancer + FreeRADIUS

## Prerequisites (manual)

Helm does **not** create the namespace or the workload ServiceAccount.

```bash
kubectl create namespace freeradius
kubectl create serviceaccount freeradius-sa -n freeradius
# OpenShift / RBAC: bind the SA to the SCC / role your platform requires.
```

Install (set SA name if yours differs):

```bash
helm upgrade --install radius ./helm/radius-apisix -n freeradius \
  --set serviceAccount.name=freeradius-sa
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components and deployment modes.
- [docs/TRAFFIC-FLOW.md](docs/TRAFFIC-FLOW.md) — TRex → Kubernetes → Redis → APISIX → FreeRADIUS path.

## Chart layout

| Path | Contents |
|------|----------|
| `templates/apisix/` | Redis, APISIX stream proxy, LB `Service` (type configurable), HPA/CronJob helpers |
| `templates/freeradius/` | **Full stack** from [`freeradius-deployment-file.yaml`](../../../freeradius-deployment-file.yaml): `radius-proxy`, `ola-electric-data`, `ather-motors-data`, TLS Secrets, ConfigMaps (under `files/freeradius/…`) |
| `files/freeradius/` | ConfigMap payloads extracted from that export (stunnel + FreeRADIUS site snippets) |

## Modes

| Values | Behaviour |
|--------|-----------|
| `freeradius.stack: true` (default) | Deploy production-style proxy + enterprise simulator pods; **disable** `freeradiusBackend` to avoid duplicate accounting |
| `freeradius.stack: false`, `freeradiusBackend.enabled: true` | Lightweight accounting-only pods for TRex / APISIX LB lab |

## Scalability

- **Simple backends**: `freeradiusBackend.autoscaling`, `backendRegistry.sync`, tune `freeradiusBackend.resources`.
- **Full stack**: scale `radius-proxy` / enterprise Deployments via `kubectl scale` or add HPA in a follow-up chart revision; keep Redis `ip_list` in sync (`BACKEND_APP=radius-proxy` for `register-backends.sh`).

## TLS

`templates/freeradius/certs-secrets.yaml` embeds dev certificates from the export. Replace with your own Secret or `stringData` in production.

---

## Grafana Dashboard

The chart ships a self-contained Grafana deployment with a pre-provisioned **RADIUS AAA - Full Operations Dashboard** that shows live data during TRex load runs.

### Install with Prometheus URL

> Grafana needs to reach your in-cluster Prometheus. Pass its service URL with `--set`:

```bash
# kube-prometheus-stack (most common)
helm upgrade --install radius ./helm/radius-apisix -n freeradius \
  --set serviceAccount.name=freeradius-sa \
  --set grafana.prometheusUrl=http://kube-prometheus-stack-prometheus.monitoring.svc:9090

# Prometheus Operator default service name
helm upgrade --install radius ./helm/radius-apisix -n freeradius \
  --set serviceAccount.name=freeradius-sa \
  --set grafana.prometheusUrl=http://prometheus-operated.freeradius.svc:9090

# Plain Prometheus (no operator)
helm upgrade --install radius ./helm/radius-apisix -n freeradius \
  --set serviceAccount.name=freeradius-sa \
  --set grafana.prometheusUrl=http://prometheus.freeradius.svc:9090
```

### Access Grafana

```bash
# Port-forward the Grafana pod to your laptop
kubectl port-forward svc/radius-apisix-grafana -n freeradius 3000:3000

# Open in browser
open http://localhost:3000
# Login: admin / admin  (change with --set grafana.adminPassword=<your-password>)
```

### Find your Prometheus service name

If you are unsure which service name to use:

```bash
kubectl get svc -A | grep -i prometheus
```

### Provisioned dashboards (Grafana folder: RADIUS AAA)

| Dashboard | UID | Covers |
|-----------|-----|--------|
| **RADIUS AAA - Full Operations** | `radius-aaa-operations` | Proxy, enterprise backends, APISIX — TPS, CPU, memory, network, TLS errors |
| **APISIX RADIUS Load Balancer & Auto-Scaling** | `apisix-radius-scaling` | Ingress PPS, APISIX Lua scaler desired vs actual replicas |
| **TRex RADIUS Load Test Overview** | `trex-radius-loadtest` | 500 TPS target gauge, realm TPS, drop/overflow |
| **Kafka RADIUS Accounting Pipeline** | `kafka-radius-accounting` | Kafka broker health, CPU, memory, throughput |
| **NTPsec / NTS Server Operations** | `ntpsec-nts-operations` | NTPsec pod health, CPU, memory, NTP/NTS network |

### Dashboard panels (Full Operations)

| Row | What you see during TRex load |
|-----|-------------------------------|
| **Traffic** | Auth+Acct TPS per realm, Accept/Reject ratio, p50/p95/p99 backend latency |
| **Pod Health** | Running pod count, container restarts, per-container ready state table |
| **CPU** | Per-container CPU cores for `radius-proxy`, `ola-electric-data`, `ather-motors-data`, `apisix-radius-lb` |
| **Memory** | Working-set bytes per container for all four deployments |
| **Network** | Rx/Tx bytes per second per pod (inbound TRex load → outbound responses) |
| **FreeRADIUS** | TLS handshake errors, backend connection pool fill, request drop/overflow rate |

## APISIX Lua auto-scaling (no KEDA)

APISIX counts every UDP :1813 packet and scales `radius-proxy` via in-cluster K8s API:

```
desired_replicas = ceil(PPS / 170)   # clamped to min=2, max=10
```

Disable with `--set apisix.scaling.enabled=false`.

## Quick deploy

```bash
./scripts/deploy.sh
./scripts/register-backends.sh
```
