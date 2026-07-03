# RADIUS AAA Server — Deployment Guide

Helm chart `helm/radius-apisix` deploys the full RADIUS accounting stack: APISIX UDP load balancer, `aaa-server` (FreeRADIUS + Kafka publisher + optional RADIUS fanout), `kafka-broker`, per-APN Kafka consumers with multi-sink support, Postgres data warehouse (optional), and `cdr-processor` (with dedicated PVC).

```
radclient (radius-load) → apisix-radius-lb:1813
  → aaa-server (FreeRADIUS + rlm_kafka + optional RADIUS fanout)
  → (parallel paths)
      - kafka-broker → per-enterprise consumers (sinks: log/http/radius)
      - (optional) direct RADIUS fanout to external destinations

Prometheus metrics (served directly by APISIX on :9091 + optional self-hosted scraper) are used for latency tracking on the accounting ingress path.
```

---

## Namespace configuration

All Kubernetes resources use the Helm helper `radius-apisix.namespace`, which resolves to `values.namespace` or, if unset, `Release.Namespace`.

**These three must match when deploying to a custom namespace:**

| Setting | Example |
|---------|---------|
| `helm upgrade --install -n <ns>` | `-n iot-radius` |
| `values.yaml` → `namespace:` | `iot-radius` |
| Deploy script `NAMESPACE=` | `NAMESPACE=iot-radius` |

Minikube umbrella chart passes namespace into the subchart:

```bash
--set radius-apisix.namespace="${NAMESPACE}"
```

### What is templated (not hardcoded)

| Resource | Namespace / DNS source |
|----------|------------------------|
| All Deployments, Services, ConfigMaps, PDBs | `{{ include "radius-apisix.namespace" . }}` |
| APISIX upstream | `aaa-server.<namespace>.svc.cluster.local:1813` |
| Kafka `bootstrap-servers` (rlm_kafka) | `{{ include "radius-apisix.kafkaBroker" . }}` → `kafka-broker.<namespace>.svc.cluster.local:9092` |
| Kafka advertised listeners | `kafka-broker.<namespace>.svc.cluster.local:9092` |
| Enterprise consumer scripts | `BROKER` from `radius-apisix.kafkaBroker` helper |
| Load generator `RADIUS_TARGET` | `apisix-radius-lb.<namespace>.svc.cluster.local` (when `loadGenerator.radiusTarget` is empty) |
| APISIX autoscaler plugin | `target_namespace` from `values.namespace` via `apisix-route` ConfigMap |

`values.yaml` defaults `namespace: freeradius` — that is an intentional default, not a hardcoded manifest. Override it for any other namespace.

### OpenShift / OCS Storage (CDR PVC)
For `cdr.storage` (dedicated PVC "cdr-pvc"):
```yaml
cdr:
  storage:
    enabled: true
    size: "5Gi"
    storageClassName: ocs-storagecluster-ceph-rbd  # your OCS StorageClass
```
If omitted, uses cluster default StorageClass. PVC is created automatically when `cdr.storage.enabled=true`.

### Intentional fixed DNS (not deployment namespace)

- `grafana.prometheusUrl` → defaults to APISIX service on port 9091 (direct access to latency metrics from the prometheus plugin). Can be changed to thanos-querier if desired.

---

## Using the Helm Chart Properly

### Install / Upgrade
```bash
helm upgrade --install aaa-proxy ./helm/radius-apisix \
  -n freeradius --create-namespace \
  --set namespace=freeradius \
  --set cdr.enabled=true \
  --set cdr.storage.enabled=true \
  --set cdr.storage.size=5Gi \
  --set cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd \
  -f my-values.yaml
```

Key values for current flow (Kafka primary):
- `cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd` → dedicated PVC (when using file CDRs).
- `kafka.enterprises[]` → defines per-APN Kafka consumers + sinks.
- `postgres.enabled` + `postgres.warehouse.enabled` → enables Postgres DW.

See root README.md for quick start.

## Minikube deployment

Use the umbrella chart `minikube-helm-charts/` for local testing with IPv4, local images, and the load generator enabled.

### Prerequisites

- Docker
- [minikube](https://minikube.sigs.k8s.io/docs/start/)
- [helm](https://helm.sh/docs/intro/install/) 3.x
- `kubectl`

### One-command deploy

```bash
./minikube-helm-charts/deploy.sh
```

This script:

1. Starts minikube if needed (`--driver=docker`)
2. Runs `undeploy.sh` (clean prior release)
3. Builds and loads arm64 images via `build-images.sh`
4. Creates namespace and service account (default: `freeradius` / `freeradius-sa`)
5. Runs `helm dependency update` and `helm upgrade --install`

### Custom namespace (minikube)

```bash
NAMESPACE=iot-radius SA=iot-radius-sa ./minikube-helm-charts/deploy.sh
```

The script passes `--set radius-apisix.namespace="${NAMESPACE}"` so ConfigMaps and service DNS stay in sync.

### Images built for minikube

| Component | Image | Notes |
|-----------|-------|-------|
| aaa-server | `sandy007x/freeradius-kafka:3.2.4-kafka-arm64-native` | Built from `freeradius/Dockerfile.arm64` |
| radius-load | `sandy007x/radius-load:minikube` | radclient + PCAP-derived attributes |
| kafka-broker | `bitnamilegacy/kafka:3.9.0` | Pulled and loaded |
| apisix-radius-lb | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11` | Pulled and loaded |

Rebuild images only:

```bash
./minikube-helm-charts/build-images.sh
```

### Verify pods

```bash
kubectl get pods -n freeradius
```

Expected Deployments: `aaa-server`, `kafka-broker`, `apisix-radius-lb`, `radius-load`, `ola-electric-data`, `ather-motors-data`, `jiociot2-data`.

### Load test (minikube)

The `radius-load` pod sleeps until you exec the load script:

```bash
./minikube-helm-charts/run-radius-load.sh
PPS=20 REPEAT=10 ./minikube-helm-charts/run-radius-load.sh
```

### Verify logs (minikube)

```bash
# APISIX UDP access log (enabled in minikube values)
kubectl logs -n freeradius deploy/apisix-radius-lb -f

# aaa-server accounting detail lines
kubectl logs -n freeradius deploy/aaa-server -f

# Enterprise APN consumer (same detail format when accountingLog.enabled)
kubectl logs -n freeradius -l app=ather-motors-data -f
```

### Teardown (minikube)

```bash
./minikube-helm-charts/undeploy.sh

# Optional: delete namespace entirely
kubectl delete namespace freeradius
```

---

## Production deployment

Production uses the `helm/radius-apisix` chart directly with Jio Artifactory images, IPv6, host networking on APISIX, and **load generator disabled by default**.

### Prerequisites

- Kubernetes cluster with LoadBalancer support (or adjust `service.apisixLb.type`)
- `kubectl` access to target namespace
- Images built and pushed to Jio virtual-all registry

### Build and push images

```bash
# aaa-server image (amd64)
./scripts/build-freeradius-kafka.sh
docker push docker.io/sandy007x/freeradius-kafka:3.2.4-kafka
# Mirror to Jio registry per your CI process

# Optional: load generator (disabled in prod by default)
./scripts/build-radius-load.sh
docker push docker.io/sandy007x/radius-load:1.0.0
```

### Production images (defaults in `helm/radius-apisix/values.yaml`)

| Component | Image |
|-----------|-------|
| aaa-server | `devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka:3.2.4-kafka` |
| kafka-broker | `devopsartifact.jio.com/docker-virtual-all/bitnamilegacy/kafka:3.9.0` |
| apisix-radius-lb | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11` |
| Enterprise consumers | Same Kafka image (consumer script in ConfigMap) |
| radius-load (optional) | `devopsartifact.jio.com/docker-virtual-all/sandy007x/radius-load:1.0.0` |
| Grafana | `devopsartifact.jio.com/docker-virtual-all/grafana/grafana:10.0.3` |

### Deploy with helper script

```bash
# Default namespace freeradius
./scripts/deploy.sh

# Custom namespace — keep values.namespace in sync
NAMESPACE=iot-radius SA=iot-radius-sa ./scripts/deploy.sh
```

### Deploy with helm directly

```bash
NS=iot-radius
SA=iot-radius-sa

kubectl create namespace "${NS}" --dry-run=client -o yaml | kubectl apply -f -
kubectl create serviceaccount "${SA}" -n "${NS}" --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install radius helm/radius-apisix \
  -n "${NS}" \
  --set namespace="${NS}" \
  --set serviceAccount.name="${SA}" \
  --wait --timeout 10m
```

### Production values overrides (common)

```bash
helm upgrade --install radius helm/radius-apisix -n "${NS}" \
  --set namespace="${NS}" \
  --set freeradius.stack.proxy.replicas=2 \
  --set apisix.replicas=2 \
  --set apisix.hostNetwork=true \
  --set loadGenerator.enabled=false \
  -f my-prod-overrides.yaml
```

### PGW Accounting Collection & Processing (session + event based, interim updates)

- Supports full collection of subscriber accounting records from PGW / NAS:
  - Session-based: Accounting-Start, Interim-Update, Accounting-Stop.
  - Event-based: Interim-Updates triggered by volume, time, or QoS changes.
  - Operator-defined interim updates: The proxy accepts and processes whatever Acct-Interim-Interval the operator/PGW configures (no hard-coded override). All Interims are published to Kafka with session_time / octets / packets counters.
- All record types flow through the same hot path (aaa-server) → Kafka for reliable multi-customer fan-out.
- See FreeRADIUS accounting docs and Alepo AAA RADIUS accounting behavior for standard Interim/Start/Stop + event triggers.

**RADIUS fanout (multi-destination) from aaa-server:**

```yaml
freeradius:
  egress:
    radiusDestinations:
      - name: primary-billing
        host: 10.20.30.40
        port: 1813
        secret: "shared-secret"
```

This adds `home_server` + replicate so Accounting-Requests (Start/Interim/Stop) are also sent to the listed RADIUS endpoints.

**Multi-protocol sinks per enterprise + configurable per-customer selection & filtering (multiple external customers simultaneously):**

The solution supports forwarding accounting records (session + event) to multiple external customers/destinations at the same time, using Kafka consumer groups (independent, parallel delivery). Selection is based on configurable parameters (apn primary + selectors).

```yaml
kafka:
  enterprises:
    - name: ola-electric
      apn: OLA.Electric
      # Configurable selection parameters (used by consumer to decide record assignment)
      selectors:
        - field: called_station
          match: "OLA.Electric"
      # Per-customer filtering (customized data delivery per record format)
      filter:
        statuses: ["start", "interim", "stop"]
        min_input_octets: 0
        min_session_time: 0
      output:
        format: "json"   # json | detail
      sinks:
        - type: log
        - type: http
          url: "https://billing.ola.example.com/v1/radius-acct"
          headers:
            Authorization: "Bearer ${TOKEN}"
        - type: radius
          host: "10.30.0.50"
          port: 1813
          secret: "rad-secret"
    # Another customer gets its own filtered view simultaneously
    - name: billing-partner-2
      apn: OLA.Electric
      filter:
        statuses: ["stop"]   # only final records for this customer
      sinks:
        - type: http
          url: "https://partner2.example.com/acct"
```

Consumers dispatch the (filtered, selected) record to every configured sink. This enables customized per-customer data delivery.

Refer to Alepo AAA RADIUS server docs (accounting flows) and FreeRADIUS (rlm_kafka, replicate, accounting policies) for equivalent behaviors.

**Note on delivery options:**

The aaa-server deployment is a single-container FreeRADIUS + rlm_kafka process (plus optional direct RADIUS fanout via `freeradius.egress.radiusDestinations`).

For delivery to external customers, use:
- Kafka + per-enterprise consumers with `sinks` (http/https or radius replay)
- Or the Postgres data warehouse for analytics
- Direct RADIUS fanout from aaa-server when configured.

**CDR generation (Phase 2 - correlates sessions into complete records with sFTP):**

```yaml
cdr:
  enabled: true
  replicas: 1
  storage:
    enabled: true
    size: "5Gi"
    localDir: "/cdrs"
    # storageClassName: "fast"
  sftp:
    enabled: true
    host: "sftp.billing.example.com"
    port: 22
    user: "cdr"
    keySecret: "cdr-sftp-key"  # secret with private key for Phase 2 sFTP
    key: "id_rsa"
    remoteDir: "/upload/cdrs"
```

- `cdr-processor` pod consumes Kafka, correlates Start+Interim(s)+Stop into one CDR JSON (duration, totals, context) written to local PVC/emptyDir.
- Files: `cdr-<session>-<ts>.json` + stdout.
- sFTP push (Phase 2) uses curl --key (preferred) or password; mount secret for key.

| Key | Prod default | Purpose |
|-----|--------------|---------|
| `loadGenerator.enabled` | `false` | No radclient pod in prod |
| `apisix.hostNetwork` | `true` | UDP :1813 on node network |
| `freeradius.listen.ipv6addr` | `"::"` | IPv6 RADIUS |
| `service.apisixLb.type` | `LoadBalancer` | External UDP entry |
| `grafana.enabled` | `true` | Dashboards (defaults to APISIX :9091 Prometheus for latency metrics) |
| `apisix.prometheus.enabled` | `true` | APISIX built-in prometheus plugin (latency metrics on :9091) |
| `prometheus.enabled` | `false` | Deploy self-hosted Prometheus (uses custom + APISIX metrics) |

### Verify production

```bash
kubectl -n "${NS}" get svc apisix-radius-lb
kubectl -n "${NS}" get pods

# Accounting path
kubectl logs -n "${NS}" deploy/aaa-server --tail=50
kubectl logs -n "${NS}" -l app=ola-electric-data --tail=20
```

### Grafana (production)

```bash
kubectl port-forward -n "${NS}" svc/radius-apisix-grafana 3000:3000
# http://localhost:3000  (default password from values: grafana.adminPassword)
```

### Prometheus & Latency Monitoring (new)

The chart supports two Prometheus backends so you can measure **latency introduced by the APISIX proxy** for TRex-generated RADIUS accounting records:

1. **Default** (recommended):
   - `grafana.prometheusUrl` points at APISIX itself (`apisix-radius-lb:9091`).
   - This directly gives you the latency metrics exposed by the APISIX prometheus plugin.
   - PodMonitor (when enabled) allows central scraping as well.

2. **Self-hosted Prometheus**:
   ```yaml
   prometheus:
     enabled: true
   ```
   - Deploys a Prometheus instance in the same namespace.
   - Grafana datasource automatically switches to the internal service.
   - Useful for minikube or clusters without OpenShift monitoring.

**Key values** (under `radius-apisix` in umbrella or directly):

```yaml
apisix:
  prometheus:
    enabled: true          # enables built-in plugin + exporter on 9091
    exportPort: 9091
prometheus:
  enabled: false           # set true only if you want a separate Prometheus scraper pod
grafana:
  bearerTokenAuth: false   # only needed if pointing at external OAuth-protected Prometheus
```

**Verifying latency details**

```bash
# Direct APISIX prometheus metrics (includes latency)
kubectl port-forward svc/apisix-radius-lb 9091:9091 -n "${NS}"
curl http://localhost:9091/apisix/prometheus/metrics | grep -E 'latency|upstream|session'

# Custom metrics
curl http://localhost:9080/radius/metrics

# Access logs now contain timing (see enhanced $session_time + $upstream_connect_time)
kubectl logs -n "${NS}" deploy/apisix-radius-lb -c apisix | grep "upstream_connect"
```

Full details, metric list, latency breakdown formula (APISIX Latency = Total – Upstream), and Grafana usage: see **[docs/observability-prometheus-and-latency.md](docs/observability-prometheus-and-latency.md)**.

### Teardown (production)

```bash
helm uninstall radius -n "${NS}"
```

---

## Architecture reference

| Deployment | Service(s) | Port | Role |
|------------|------------|------|------|
| `apisix-radius-lb` | `apisix-radius-lb` | UDP 1813 | RADIUS accounting LB → `aaa-server` |
| `aaa-server` | `aaa-server`, `aaa-server-lb`, … | UDP 1812/1813 | FreeRADIUS + `rlm_kafka` + optional RADIUS fanout |
| `kafka-broker` | `kafka-broker` | TCP 9092 | Event bus |
| `ola-electric-data` | — | — | Multi-sink consumer (log/http/radius) for `OLA.Electric` |
| `ather-motors-data` | — | — | Multi-sink consumer for `Ather.Motors` |
| `jiociot2-data` | — | — | Multi-sink consumer for `JIOCIOT2` |
| `cdr-processor` | — | — | Session correlator → CDRs (when `cdr.enabled`) |
| `radius-load` | — | — | Optional radclient load (minikube) |

### Key ConfigMaps

| ConfigMap | Contents |
|-----------|----------|
| `apisix-config` / `apisix-route` | APISIX stream proxy + upstream to `aaa-server.<ns>.svc.cluster.local` |
| `aaa-server-config` | FreeRADIUS `radiusd.conf`, sites, `detail` + optional `cdr-detail` + home servers |
| `aaa-server-rlm-kafka` | `bootstrap-servers = kafka-broker.<ns>.svc.cluster.local:9092` |
| `<enterprise>-consumer` | Per-APN consumer with multi-sink dispatch (log/http/radius) |
| `cdr-processor` | Correlator script + state handling for complete CDRs |

### Smoke test without load generator

From a throwaway pod in the **same namespace**:

```bash
kubectl run radtest -n "${NS}" --rm -i --restart=Never \
  --image=freeradius/freeradius-server:latest -- \
  sh -c 'echo "User-Name=test, Acct-Status-Type=Start, Called-Station-Id=Ather.Motors, Acct-Session-Id=smoke-1, NAS-IP-Address=127.0.0.1" \
  | radclient aaa-server:1813 acct testing123'
```

Use the short service name `aaa-server` — it resolves within the namespace. For cross-namespace access, use `aaa-server.${NS}.svc.cluster.local`.

---

## Troubleshooting

| Symptom | Check |
|---------|-------|
| APISIX `no valid upstream node` | Upstream DNS must match deployed namespace; restart APISIX after namespace/rename changes: `kubectl rollout restart deploy/apisix-radius-lb -n "${NS}"` |
| No APISIX access logs | Ensure `apisix.accessLog.enabled: true` (minikube); plugin runs in `preread` phase for UDP |
| No aaa-server accounting lines | `freeradius.accountingLog.enabled: true`; `detail` module mounted in `aaa-server-config` |
| Consumer shows no APN matches | Confirm `Called-Station-Id` in packets matches enterprise `apn` in values |
| Kafka connection errors | Verify `kafka-broker.<namespace>.svc.cluster.local:9092` from aaa-server pod: `kubectl exec -n "${NS}" deploy/aaa-server -- getent hosts kafka-broker` |

---

## Enterprise APN log masking

Masking of PII (User-Name, Calling-Station-Id, NAS/Framed IPs) is implemented at **aaa-server** FreeRADIUS `update request` (before kafka + detail modules). Masked values are used in aaa-server logs, published to Kafka, and seen by all enterprise consumers + sinks. APN is never masked. This satisfies "masking at the aaa server configurations".

Configure via `kafka.enterpriseMasking` (enabled by default). Full details: [docs/masking-account-info.md](masking-account-info.md).

```bash
# Example: disable masking entirely (cleartext everywhere)
helm upgrade radius helm/radius-apisix -n "${NS}" \
  --reuse-values \
  --set kafka.enterpriseMasking.enabled=false
```

## Current Data Flow (Kafka primary)

High-level:

- Source → APISIX (UDP 1813) → aaa-server FreeRADIUS (UDP 1813)
- FR (with masking + kafka publish) returns ACK immediately and publishes JSON to Kafka topic `radius-accounting-events`
- (Optional) RADIUS fanout via `freeradius.egress.radiusDestinations` using the replicate module
- Kafka consumers (per enterprise) filter and dispatch to sinks (log / http / radius)

The aaa-server deployment contains only the main FreeRADIUS container.

| Component | Log / data content |
|-----------|--------------------|
| `aaa-server` | Masked (per enterpriseMasking) + Kafka publish |
| Kafka topic | Masked JSON |
| enterprise consumers + sinks | Masked (APN clear) |

---

## Postgres Data Warehouse

Postgres is used as a central data warehouse for collecting and processing subscriber accounting records from PGW.

### Accounting support
- **Session-based accounting**: Start, Interim-Update, Stop (Acct-Status-Type 1/3/2).
- **Event-based accounting**: Volume, time, and QoS changes delivered via Interim-Update records.
- **Interim updates**: Full support for operator-defined intervals (the `Acct-Interim-Interval` attribute is captured and honored; the proxy transparently forwards whatever interval the PGW/operator configures).

All records are published by the `aaa-server` to the shared Kafka topic and ingested by the `warehouse-writer`.

### Tables
- `accounting_events`: Raw fact table (one row per accounting request). Includes all enriched fields (octets, packets, session_time, interim_interval, 3GPP attrs, raw_json).
- `sessions`: Correlated session records (live updated by the ingester for complete CDRs with duration and totals).
- `accounting_daily`: Daily aggregates per APN (for fast reporting).

### Configuration
```yaml
postgres:
  enabled: true
  warehouse:
    enabled: true
    batchSize: 200
    flushIntervalSeconds: 5
    correlateSessions: true
    allowedApns: ""        # selection parameter — only persist matching APNs (per-customer)
    retentionDays: 90      # ingester prunes old data
```

The ingester runs a continuous loop:
- Consumes Kafka events
- High-TPS `COPY` inserts + batching
- Updates sessions for correlation
- Applies retention and APN filters
- Includes reconnection + rate logging

### Per-customer
- Use `allowedApns` for DW subsetting.
- Enterprises can also declare `sinks: [{type: postgres}]` for additional filtered writes.
- Query with your APN + filters (see `sample_queries.sql`).

### Enable
- Minikube: `POSTGRES=1 ./minikube-helm-charts/deploy.sh`
- Or set in values and run normal Helm upgrade.

### Usage
```bash
kubectl logs -n freeradius deploy/warehouse-writer -f
kubectl exec -it statefulset/postgres -n freeradius -- psql -U radiusdw -d radius_accounting
# \i /docker-entrypoint-initdb.d/schema.sql   (if needed)
```

See:
- `files/warehouse/ingest_to_postgres.py`
- `files/warehouse/sample_queries.sql`
- `helm/radius-apisix/files/warehouse/README.md`
- `helm/radius-apisix/values.yaml` (postgres section)

## Minikube chart updates

After editing `helm/radius-apisix/`, refresh the packaged subchart before upgrading the umbrella release:

```bash
helm dependency update minikube-helm-charts
helm upgrade radius minikube-helm-charts -n freeradius -f minikube-helm-charts/values.yaml
```

---

## File index

| Path | Purpose |
|------|---------|
| `helm/radius-apisix/` | Production Helm chart |
| `helm/radius-apisix/templates/_helpers.tpl` | `radius-apisix.namespace`, `radius-apisix.kafkaBroker` |
| `minikube-helm-charts/` | Umbrella chart + deploy scripts |
| `scripts/deploy.sh` | Production one-liner deploy |
| `scripts/build-freeradius-kafka.sh` | Build aaa-server image |
| `scripts/build-radius-load.sh` | Build radius-load image |
| `load-generator/` | radclient load image source |
| `masking-account-info.md` | Enterprise APN PII masking |
| `architecture.md` | End-to-end architecture overview |