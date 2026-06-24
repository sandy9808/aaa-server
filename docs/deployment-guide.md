# RADIUS AAA Server — Deployment Guide

Helm chart `helm/radius-apisix` deploys the full RADIUS accounting stack: APISIX UDP load balancer, `aaa-server` (FreeRADIUS + Kafka publisher + mTLS fanout), `kafka-broker`, separate per-APN mTLS receivers (stunnel + socat + freeradius), separate Kafka consumers, and `cdr-processor` (with dedicated PVC).

```
radclient (radius-load) → apisix-radius-lb:1813
  → aaa-server (rlm_kafka + stunnel client mTLS)
  → (parallel paths)
      - kafka-broker → ola-electric-data-consumer (sinks)
      - mTLS (stunnel) → ola-electric-data (stunnel server + socat + freeradius)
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

- `grafana.prometheusUrl` → OpenShift cluster monitoring (`openshift-monitoring.svc.cluster.local`) — environment-specific, not the RADIUS namespace.

---

## Using the Helm Chart Properly

### Install / Upgrade
```bash
helm upgrade --install aaa-proxy ./helm/radius-apisix \
  -n freeradius --create-namespace \
  --set namespace=freeradius \
  --set stunnel.enabled=true \
  --set cdr.enabled=true \
  --set cdr.storage.enabled=true \
  --set cdr.storage.size=5Gi \
  --set cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd \
  -f my-values.yaml
```

Key values for current flow (separate mTLS + Kafka paths):
- `stunnel.enabled=true` → enables mTLS receiver pods.
- `cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd` → dedicated PVC.
- `kafka.enterprises[]` → defines both consumer and mTLS receiver per APN.
- Separate pods: `<apn>-data` (mTLS: stunnel+socat+freeradius) and `<apn>-data-consumer` (Kafka).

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
| apisix-radius-lb | `apache/apisix:3.11.0-debian` | Pulled and loaded |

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
| apisix-radius-lb | `devopsartifact.jio.com/docker-virtual-all/apache/apisix:3.11.0-debian` |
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

**Stunnel + socat for secure outgoing RadSec with mTLS (air-gapped self-signed certs via separate Secrets - no kubectl needed):**

Provide base64 in your values file (generate locally with openssl, base64 the files, put in my-values.yaml, then `helm install -f my-values.yaml`).

The chart creates the Secrets from the base64 data.

```yaml
stunnel:
  enabled: true
  certs:
    server:
      secretName: stunnel-server-certs
      ca: <base64 of ca.crt>
      cert: <base64 of server.crt>
      key: <base64 of server.key>
    client:
      secretName: stunnel-client-certs
      ca: <base64 of ca.crt>
      cert: <base64 of client.crt>
      key: <base64 of client.key>
```

Generate example (on your machine):

```bash
openssl req -x509 -newkey rsa:2048 -keyout ca.key -out ca.crt -days 365 -nodes -subj "/CN=CA"
# similar for server and client certs
base64 -w 0 ca.crt > ca.b64
# use content of *.b64 in the my-values.yaml under the fields
```

The templates will create the Secrets with the data you provide. Stunnel uses them for mTLS.

```bash
# CA (shared)
openssl req -x509 -newkey rsa:2048 -keyout ca.key -out ca.crt -days 365 -nodes -subj "/CN=CA"
# Server
openssl req -newkey rsa:2048 -keyout server.key -out server.csr -nodes -subj "/CN=server"
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out server.crt -days 365
# Client
openssl req -newkey rsa:2048 -keyout client.key -out client.csr -nodes -subj "/CN=client"
openssl x509 -req -in client.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out client.crt -days 365
# (Optional legacy) Secrets via kubectl — not required
# kubectl create secret generic stunnel-server-certs \
#   --from-file=ca.crt --from-file=server.crt --from-file=server.key -n "${NS}"
# ... same for client
```

**Preferred (pure Helm, no kubectl):** put the base64 content directly under `stunnel.certs.*` in your values file (or --set). The chart templates create the two Secrets at install/upgrade time. This is air-gap friendly.

Stunnel sidecars enforce mTLS using the mounted certs (client certs present on aaa-server side too).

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
| `grafana.enabled` | `true` | Dashboards + Thanos datasource |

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

## Current Data Flow (UDP → TCP conversion via socat + mTLS RadSec via stunnel)

(See docs/minikube-helm-charts.md for full diagram.)

High-level:

- Source → APISIX (UDP 1813) → aaa-server FreeRADIUS (UDP 1813)
- FR (with masking + kafka publish) proxies to local UDP 18130 (stunnel-out realm)
- socat (aaa-server): `UDP4-LISTEN:18130,fork TCP4:127.0.0.1:18131`
- stunnel (aaa-server client): 127.0.0.1:18131 → mTLS (client certs from stunnel-client-certs Secret) → enterprise svc:1813
- stunnel (enterprise server [radius-acct-in]): [::]:1813 accepts mTLS (server certs + requireCert from stunnel-server-certs) → 127.0.0.1:18132
- socat (enterprise): `TCP4-LISTEN:18132,fork UDP4:127.0.0.1:1813`
- FreeRADIUS (enterprise): receives UDP 1813 (or sinks dispatch)

Kafka path runs in parallel for async events / CDRs. Internal loopbacks use IPv4/127.0.0.1; external supports IPv6. Certs via separate Secrets (base64 in values → Secret on install). 

| Component | Log / data content |
|-----------|--------------------|
| `aaa-server` | Masked (per enterpriseMasking) |
| Kafka topic | Masked JSON |
| enterprise pods + sinks | Masked (APN clear) |

---

## Postgres Data Warehouse (new)

Use Postgres as the central analytics / data warehouse for all subscriber accounting records.

```yaml
postgres:
  enabled: true
  warehouse:
    enabled: true
    batchSize: 200
    correlateSessions: true
```

- `accounting_events` table: every Start/Interim/Stop (session + event-based records with octets, packets, interim_interval, 3GPP attrs, raw_json).
- `sessions` table: correlated view (updated in the continuous ingester loop).
- The `warehouse-writer` deployment runs a Python Kafka→Postgres processing **loop** (poll → batch → insert → flush on size/timer).
- All data from PGW flows through Kafka → writer (high TPS friendly with COPY + batch).
- Configurable selection: `postgres.warehouse.allowedApns: "OLA.Electric,JIOCIOT2"` + per-enterprise sinks (type: postgres) for filtered delivery.
- High-TPS + retention: `retentionDays: 90` (ingester prunes old rows in the continuous loop).
- Per-customer: query by `apn` + your `filter` criteria. Example:
  ```sql
  SELECT * FROM accounting_events
  WHERE apn = 'OLA.Electric' AND status = 'stop' AND input_octets > 1000000
  ORDER BY received_at DESC LIMIT 100;
  ```
- Enable in minikube for testing: `POSTGRES=1 ./minikube-helm-charts/deploy.sh` or uncomment in values.
- The ingester loop includes reconnection, rate logging, event_time, COPY batching for high TPS.

Connect / inspect:
```bash
kubectl logs -n freeradius deploy/warehouse-writer -f
kubectl exec -it statefulset/postgres -n freeradius -- psql -U radiusdw -d radius_accounting
```

See `files/warehouse/ingest_to_postgres.py` (the loop) + `files/warehouse/README.md`.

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