# IoT AAA Proxy

RADIUS accounting proxy using Kafka for event bus, optional RADIUS fanout, and Phase 2 features for CDR and HTTPS/REST delivery.

## Features

- Collect and process subscriber accounting records from PGW:
  - Session-based (Start, Interim-Update, Stop)
  - Event-based (volume, time, QoS changes via Interim-Updates)
  - Support for interim updates per operator-defined intervals (`Acct-Interim-Interval`)
- **Postgres Data Warehouse**: full structured storage + correlation.
  - `accounting_events` (raw records with octets/packets/interim_interval + raw_json)
  - `sessions` (live correlated CDRs)
  - `accounting_daily` (aggregates)
  - Continuous ingester loop with high-TPS COPY, retention, per-customer `allowedApns` selection.
- Support concurrent sessions with high TPS rates for IoT Customers (tuned FreeRADIUS thread pool, Kafka partitions, ingester COPY batching)
- Forwarding of accounting records to multiple external customers/destinations simultaneously, based on configurable selection parameters (per-enterprise selectors + APN routing via Kafka + DW `allowedApns`)
- Configurable, per-customer filtering for each record format (enterprise `filter` + `sinks`, DW `allowedApns` + SQL)
- 3GPP compliance for session and event based accounting (2.3, 2.4)
- CDR generation with correlation (2.7) — now also persisted in Postgres DW
- Multi endpoint distribution with RADIUS and HTTPS/REST (2.8)
- IPv6 support
- **Observability & Latency Monitoring**: Built-in APISIX prometheus plugin + custom metrics + optional self-hosted Prometheus. Grafana defaults to APISIX's own Prometheus endpoint (:9091) for tracking latency introduced by the proxy. See [docs/observability-prometheus-and-latency.md](docs/observability-prometheus-and-latency.md).

## Data Flow

The current data flow for accounting records is Kafka-centric:

1. Source (e.g., PGW or load generator) sends **UDP** Accounting-Request to apisix-radius-lb:1813.

2. APISIX forwards the UDP packet to aaa-server:1813 (UDP).

3. FreeRADIUS in aaa-server container receives it, applies PII masking, publishes the record to Kafka (`radius-accounting-events`), and immediately returns an Accounting-Response ACK. No blocking on downstream.

4. (Optional) If `freeradius.egress.radiusDestinations` are configured, accounting packets are also fanned out directly via RADIUS (using the replicate module).

Kafka consumers (one per enterprise/customer) then consume the events and dispatch to configured sinks (log, http/https, radius).

The same events feed the optional Postgres Data Warehouse (continuous ingester loop) for structured queries, correlation, and analytics.

See [docs/architecture.md](docs/architecture.md) for the full diagram and DW details.

See [docs/architecture.md](docs/architecture.md), [docs/deployment-guide.md](docs/deployment-guide.md) and [docs/minikube-helm-charts.md](docs/minikube-helm-charts.md) for more.

## Observability

Prometheus metrics (standard APISIX + custom RADIUS) + Grafana dashboards are available.

- By default Grafana points directly at the APISIX Prometheus endpoint (`:9091`) for latency metrics.
- Optional self-hosted Prometheus or OpenShift thanos-querier also supported.
- Standalone: enable `prometheus.enabled: true` for an in-cluster Prometheus that Grafana auto-discovers.
- Latency details for the APISIX proxy layer (critical for TRex-generated accounting records) are exposed via the built-in prometheus plugin on port 9091 and enhanced access logs.

Dedicated guide: [docs/observability-prometheus-and-latency.md](docs/observability-prometheus-and-latency.md) (includes reference to iperf chart patterns used).

In addition to proxy-introduced latency, we also instrument the FreeRADIUS server itself (Option A) to capture real application latency (`server_time` + `app_latency` fields) inside the accounting records sent to Kafka. See the same doc for details.

## Usage

### Prerequisites
- Kubernetes cluster (OpenShift recommended for OCS storage)
- Helm 3+
- Images built/pulled (see below)

### Quick Helm Install
```bash
# Basic (uses defaults, emptyDir for CDR)
helm upgrade --install aaa-proxy ./helm/radius-apisix \
  --namespace freeradius --create-namespace \
  --set namespace=freeradius \
  --set cdr.enabled=true \
  --set cdr.storage.enabled=true \
  --set cdr.storage.size=5Gi \
  --set cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd

# With custom values
helm upgrade --install aaa-proxy ./helm/radius-apisix -f my-values.yaml \
  --namespace freeradius --create-namespace
```

### Custom Values Example (key parts for OpenShift + CDR)
```yaml
namespace: freeradius

apisix:
  enabled: true

cdr:
  enabled: true
  storage:
    enabled: true
    size: "5Gi"
    storageClassName: ocs-storagecluster-ceph-rbd  # OpenShift OCS
  sftp:
    enabled: false

kafka:
  enabled: true
  enterprises:
    - name: ola-electric
      apn: OLA.Electric
      deployment: ola-electric-data
      # ...
```

### Delivery Paths
- Kafka path (primary): `ola-electric-data-consumer` (and similar) — consumes from Kafka and dispatches to per-customer sinks (log / http / radius).
- Optional direct RADIUS fanout from aaa-server when `freeradius.egress.radiusDestinations` is configured.

See [docs/deployment-guide.md](docs/deployment-guide.md) for full guide, prerequisites, verification, and OpenShift specifics.

### Build & Push Images (if needed)
See scripts/ and minikube-helm-charts/.

### Verify
```bash
kubectl get pods -n freeradius -l app=aaa-server
kubectl logs -n freeradius deploy/apisix-radius-lb -c apisix | head -20
```

## Branch

This is the dev branch focused on the Kafka + Postgres data warehouse architecture.

The aaa-server deployment is a pure FreeRADIUS + rlm_kafka container (with optional direct RADIUS fanout).

