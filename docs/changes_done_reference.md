# Changes Done Reference

Delta from the **base commit** to the current `main` branch. Use this file to understand what changed, why, and how to roll back.

---

## Base commit (revert point)

| Field | Value |
|-------|-------|
| Commit | `477cce9` — `chore: Sync local NTS setup and test client changes` |
| Git tag | `base-pre-observability` |
| Date | Pre-observability / pre-Kafka stack |

To inspect the base state:

```bash
git show base-pre-observability
git diff base-pre-observability..HEAD --stat
```

To revert the entire delta (destructive — review first):

```bash
git checkout base-pre-observability -- .
```

---

## IoT AAA Proxy Accounting Enhancements (2026 session)

- Collect/process subscriber accounting records from PGW:
  - Full session-based (Start / Interim-Update / Stop)
  - Event-based (volume / time / QoS delivered in Interim-Updates)
  - Operator-defined interim intervals supported (pass-through of Acct-Interim-Interval)
- High TPS concurrent sessions for IoT: bumped FreeRADIUS thread pool (64/256), default aaa-server replicas=2, kafka partitions=6, enriched counters (packets + interim)
- Simultaneous forwarding to multiple external customers/destinations using configurable selection parameters (enterprises[].selectors + apn routing in per-customer consumers)
- Configurable per-customer filtering + record formats (enterprises[].filter {statuses,min_*}, .output.format, sinks). Enables customized data delivery.
- Enriched Kafka JSON + detail output + CDR with input/output_packets + interim_interval.
- **Postgres Data Warehouse**:
  - Tables: accounting_events (raw + all fields including interim_interval), sessions (correlated CDRs), accounting_daily (aggregates)
  - warehouse-writer: continuous loop with Kafka consumer, high-TPS COPY, retention pruning, allowedApns selection
  - Per-customer DW subsets + full SQL access for analytics
  - Integrates with the same accounting topic (full session + event-based support)
- References: Alepo AAA RADIUS accounting (Start/Interim/Stop + interim events), FreeRADIUS rlm_kafka + accounting + replicate module docs.

## Current state (latest)

As of the latest commit:

- Pure Kafka + Postgres data warehouse architecture
- aaa-server is single-container FreeRADIUS + rlm_kafka (no sidecars)
- PII masking implemented at aaa-server FreeRADIUS config (update request before kafka/detail) — masked in logs + Kafka
- RADIUS fanout (aaa-server `freeradius.egress.radiusDestinations`)
- Enterprise multi-sink distribution (`kafka.enterprises[].sinks`: log / http / https / radius)
- Postgres DW for accounting records (events + sessions + aggregates)
- CDR generation + session correlation (`cdr.enabled=true` + `cdr-processor` deployment with local storage + optional sFTP export)
- Enriched Kafka messages for event-based + session correlation (interim octets, charging_id, RAT, etc.)

## Previous state (before 3GPP features)

As of the commit before the 2.3/2.4/2.7/2.8 implementation (approx `997fd3d`):

```
radius-load (radclient) → apisix-radius-lb:1813
  → aaa-server (freeradius-kafka / rlm_kafka publisher, cleartext detail logs)
  → kafka-broker (topic: radius-accounting-events, cleartext JSON)
  → ola-electric-data / ather-motors-data / jiociot2-data
      → format-accounting-detail.sh masks PII in pod stdout only
```

| Rename (old → new) | Notes |
|--------------------|-------|
| `radius-proxy` → `aaa-server` | FreeRADIUS + Kafka producer |
| `radius-kafka` → `kafka-broker` | Bitnami Kafka service/deployment |
| TRex minikube pod → `radius-load` Deployment | radclient + PCAP txt; `helm/radius-apisix` `loadGenerator` |

**Key docs:** [docs/deployment-guide.md](deployment-guide.md) · [docs/architecture.md](architecture.md) · [docs/masking-account-info.md](masking-account-info.md) · [docs/observability-prometheus-and-latency.md](observability-prometheus-and-latency.md)

---

## 3GPP Compliance Features Added (2.3 / 2.4 / 2.7 / 2.8)

Implemented full support in `helm/radius-apisix` for:

- **2.3 Session-based accounting**: All `Acct-Status-Type` (Start=1, Interim-Update=3, Stop=2) received, processed, published. Session correlation via `Acct-Session-Id` + `3GPP-Charging-Id`.
- **2.4 Event-based accounting**: Interim-Updates now include volume/time counters (`input_octets`/`output_octets`/`session_time`) + 3GPP QoS fields (`rat_type`, `framed_ipv6_prefix` etc.). Proxy is transparent; triggers driven by upstream GW.
- **2.7 CDR generation (Phase 2)**: New `cdr:` block. `cdr-processor` Deployment consumes Kafka, correlates Start+Interim(s)+Stop into complete per-session CDRs (duration, totals, context), writes JSON files to local storage (emptyDir or PVC) + stdout. sFTP export (Phase 2) with keySecret or password support via curl --key.
- **2.8 Multi-endpoint distribution (Phase 2)**:
  - `freeradius.egress.radiusDestinations[]` → direct RADIUS fanout from aaa-server (home_server + replicate module + Replicate-To).
  - Per-enterprise `sinks[]` in `kafka.enterprises` (HTTPS/REST API egress in Phase 2):
    - `type: log` (existing)
    - `type: http/https` (curl POST to REST APIs)
    - `type: radius` (radclient replay)
  - Consumers dispatch to all sinks.
  - Secure delivery now via Kafka consumers with sinks (http/https/radius) or direct RADIUS fanout. No sidecars in aaa-server.

  **Current data flow (Kafka primary):**
  aaa-server publishes to Kafka topic. Kafka consumers per enterprise dispatch to sinks or Postgres DW. Optional direct RADIUS fanout from aaa-server. See [docs/architecture.md](architecture.md) for full steps.

**Helm values highlights** (see values.yaml):

```yaml
freeradius:
  egress:
    radiusDestinations:
      - name: billing-1
        host: 10.20.30.40
        secret: "s3cr3t"

kafka:
  enterprises:
    - name: ola-electric
      ...
      sinks:
        - type: http
          url: https://billing.ola.example.com/v1/acct
        - type: radius
          host: 10.30.0.50
          secret: "rad-secret"

cdr:
  enabled: true
  storage:
    enabled: true
    size: "2Gi"
    localDir: "/cdrs"
  sftp:
    enabled: true
    host: sftp.example.com
    ...
```

Also:
- Richer `rlm_kafka` `messages.conf` (charging_id + octets on interim + extra 3GPP attrs).
- `cdr-detail` module + emptyDir support on aaa-server.
- Chart version → 0.7.0.

**Files changed:**
- `helm/radius-apisix/values.yaml`, `templates/kafka/aaa-server*.yaml`, `enterprise-consumers.yaml`, `cdr-processor.yaml` (new)
- New `files/kafka/cdr-correlator.sh`
- Docs updated (this file, architecture.md, deployment-guide.md)

These satisfy the 3GPP MVP requirements for session/event accounting, CDR generation, and protocol-flexible multi-destination egress (RADIUS in Ph1, HTTPS ready).

**Minikube deploy:**

```bash
./minikube-helm-charts/deploy.sh
PPS=10 REPEAT=5 ./minikube-helm-charts/run-radius-load.sh
```

**Prod deploy:**

```bash
./scripts/build-freeradius-kafka.sh
./scripts/deploy.sh
```

---

## Commit history since base

| Commit | Summary |
|--------|---------|
| `997fd3d` | Rename to `aaa-server`/`kafka-broker`; `radius-load` Helm generator; enterprise-only PII masking; deployment + masking docs |
| `2be9c65` | Long-running TRex Deployment (superseded by `radius-load` in `997fd3d`) |
| `2c5033b` | Scalable RADIUS AAA stack, PCAP-realistic TRex traffic, Grafana dashboards, APISIX metrics/scaling hooks |
| `bf722ed` | Ignore Python bytecode artifacts |
| `becc9e1` | Integrate `rlm_kafka`, remove Redis, simplify layout |
| `7cb39a7` | Fix `freeradius-kafka` amd64 Docker build, dual tags (`sandy007x` + Jio virtual-all) |
| `091ab75` | Add `namespace` key in values, this reference doc |
| `52fb249` | Kafka-mode `radius-proxy` and per-APN enterprise consumer deployments |
| `5cce06b` | Fix `ModuleNotFoundError: radius_packet_profile` on TRex host; add `install-trex-load.sh` |
| `a3dea29` | Consolidate TRex load test into single self-contained `radload.py` |
| `013fefb` | Remove obsolete `trex/` utilities (`extract_pcap_profile.py`, `pcap_profile.json`, `pcap_replay.sh`) |
| `b402ebb` | Minikube-validated Kafka stack (IPv4, APISIX exec probes, arm64 image) |
| `ec55ae8` | `minikube-helm-charts/` directory + prod fixes from local testing |
| `9424f4c` | Minikube TRex pod (`trexcisco/trex`) + data-flow documentation |

---

## What changed (by area)

### 1. Architecture

**Before (base):** TRex → APISIX → FreeRADIUS proxy → direct enterprise backends. No Kafka.

**After (Kafka mode):** TRex → APISIX → `radius-proxy` (rlm_kafka publisher) → Kafka topic → per-APN enterprise consumer deployments.

```
TRex (Accounting-Request)
    → APISIX stream LB (:1813)
        → radius-proxy (freeradius-kafka image, accounting-only)
            → Kafka topic: radius-accounting-events
                → ola-electric-data   (consumer group: ola-electric-apn-consumer, APN: OLA.Electric)
                → ather-motors-data   (consumer group: ather-motors-apn-consumer, APN: Ather.Motors)
                → jiociot2-data       (consumer group: jiociot2-apn-consumer, APN: JIOCIOT2)
```

All stack deployments live under `helm/radius-apisix/templates/kafka/`. Direct proxy path to enterprises removed in favor of async Kafka delivery.

Kafka is **optional** (`kafka.enabled` in `values.yaml`) but enabled by default.

### 2. FreeRADIUS + Kafka module (new)

| Path | Purpose |
|------|---------|
| `freeradius/Dockerfile` | Multi-stage build: compile FreeRADIUS 3.2.4 + vendored `rlm_kafka`, runtime on `freeradius-server` base |
| `freeradius/rlm_kafka/` | Vendored [thebinary/rlm_kafka](https://github.com/thebinary/rlm_kafka) — C module, raddb configs |
| `scripts/build-freeradius-kafka.sh` | Builds `linux/amd64`, tags `docker.io/sandy007x/freeradius-kafka:3.2.4-kafka` and `devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka:3.2.4-kafka` |
| `helm/.../kafka-config.yaml` | FreeRADIUS `kafka` module config — JSON messages per `Acct-Status-Type` |
| `helm/.../kafka/kafka.yaml` | In-cluster Bitnami Kafka deployment |

**Images (values.yaml):**

```yaml
freeradius:
  image:
    repository: devopsartifact.jio.com/docker-virtual-all/freeradius/freeradius-server
  kafkaImage:
    repository: devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka
    tag: "3.2.4-kafka"
```

Build locally with `REGISTRY=docker.io` if Jio registry TLS fails; cluster still pulls via `devopsartifact.jio.com/docker-virtual-all/...`.

### 3. Redis removed

- Redis template and registration scripts dropped.
- Session/state is not stored in Redis; accounting flows are async via Kafka instead.

### 4. Helm chart (`helm/radius-apisix/`)

| Change | Detail |
|--------|--------|
| `namespace: freeradius` | Top-level key — single place to set target K8s namespace |
| `grafana.dashboards.namespace` | Restored; empty string inherits top-level `namespace` |
| APISIX | 2 replicas, optional TPS-based scaling plugin, metrics endpoint |
| Kafka | Optional in-cluster broker, topic `radius-accounting-events`, 72h retention |
| Grafana | 5 dashboards (AAA ops, Kafka accounting, APISIX scaling, TRex load test, NTPsec) |
| PDB | Pod disruption budgets for `radius-proxy` and APISIX |
| RBAC | APISIX ServiceAccount can scale `radius-proxy` when scaling is enabled |
| Legacy proxy configs | Removed unused `et-dummy`, `proxy-dummy` trees |

### 5. TRex load testing (`trex/`)

| Change | Detail |
|--------|--------|
| `radload.py` | **Single self-contained script** — packet builder + TRex STL runner + built-in PCAP profile (no extra modules or JSON files) |
| `trex_cfg.yaml` | TRex server NIC config for indrahost (Mellanox `a2:00.0` / `a2:00.1`) |
| `scripts/install-trex-load.sh` | Copies only `radload.py` to `/opt/trex/v3.06/` on the TRex host |
| `--udp-direct` | Fallback — same packet builder, raw UDP socket (no TRex server) |
| `trex_cfg.minikube.yaml` | TRex cfg for `trexcisco/trex` pod (`eth0`, `low_end`) |
| `minikube-helm-charts/trex-pod.yaml` | Pod `trex-radius-load`: **`trexcisco/trex`** server + `python:3.11-slim` radload client |
| `minikube-helm-charts/trex-server-start.sh` | Official image: create veth0/veth1, run `./t-rex-64 -i` |
| `minikube-helm-charts/trex-radload-start.sh` | Waits for TRex RPC :4501, STL or `--udp-direct` fallback to APISIX LB |
| `minikube-helm-charts/run-trex-load.sh` | Pull/load images, ConfigMap, apply pod |
| **Removed** | `trex_radius_runner.py`, `radius_packet_profile.py`, `pcap_profile.json`, `extract_pcap_profile.py`, `pcap_replay.sh` (merged into or superseded by `radload.py`) |
| **Bug fix** | Resolved `ModuleNotFoundError: No module named 'radius_packet_profile'` when running `python3 radload.py` on indrahost |

Traffic is **Accounting-Request only** (Start / Stop) across 3 APNs — no Access-Request / auth path in the load profile.

**How to run on indrahost:**

```bash
# Terminal 1 — TRex server
cp trex/trex_cfg.yaml /etc/trex_cfg_radius.yaml
/opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml

# Terminal 2 — load test (one file only)
./scripts/install-trex-load.sh
cd /opt/trex/v3.06
python3 radload.py --pps 500 --duration 300
```

**Minikube load test (official TRex Docker image):**

```bash
./minikube-helm-charts/deploy.sh
./minikube-helm-charts/run-trex-load.sh          # pulls trexcisco/trex, loads into minikube
PPS=100 DURATION=300 ./minikube-helm-charts/run-trex-load.sh
kubectl logs -n freeradius trex-radius-load -f
```

Image: [trexcisco/trex](https://hub.docker.com/r/trexcisco/trex) — two-container pod (shared network): privileged TRex server (`-i` interactive STL) + Python 3 `radload.py` client on `127.0.0.1:4501`. On minikube/arm64, STL TX may not reach cluster UDP services (old amd64 image); client auto-falls back to `--udp-direct` while the official TRex server still runs.

**Bare metal (full TRex STL):**

```bash
./scripts/install-trex-load.sh
/opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml   # terminal 1
python3 /opt/trex/v3.06/radload.py --pps 500 --duration 300        # terminal 2
```

### 6. Documentation cleanup

Removed verbose docs superseded by this file and the lean chart layout:

- `README.md`, `ARCHITECTURE.md`, `RADIUS Traffic Load Testing.md`
- `helm/radius-apisix/README.md`, `docs/ARCHITECTURE.md`, `docs/TRAFFIC-FLOW.md`
- `ntpsec-setup/README.md`

### 7. Deploy script

`scripts/deploy.sh` — creates namespace + ServiceAccount, runs `helm upgrade --install` with `--set namespace=...` aligned to `values.yaml`.

---

## Why Kafka is the game changer (accounting-only use case)

This stack handles **RADIUS Accounting** — not Access-Authentication. That constraint shapes why Kafka fits perfectly.

### What we actually process

From TRex and production PCAPs, traffic is:

- `Accounting-Request` with `Acct-Status-Type` = **Start**, **Stop**, **Interim-Update**
- Session identifiers (`Acct-Session-Id`, `Acct-Unique-Session-Id`)
- Usage counters (input/output octets, session time)
- Subscriber context (User-Name, Called/Calling-Station-Id, Framed-IPv6-Prefix)

FreeRADIUS answers with `Accounting-Response` — a lightweight ACK. **No accept/reject decision, no policy engine latency, no subscriber database lookup on the hot path.** The valuable payload is the accounting record itself, not the UDP reply.

### Why that makes Kafka ideal

| Problem without Kafka | How Kafka solves it |
|----------------------|---------------------|
| Accounting is high-volume fire-and-forget UDP — downstream billing/analytics can't keep pace | Kafka absorbs bursts; consumers read at their own rate |
| Multiple teams need the same session events (billing, ops, data lake, fraud) | One topic, many consumer groups — no duplicate RADIUS plumbing |
| Backend outage would force dropping records or blocking proxy work | `rlm_kafka` publishes asynchronously; RADIUS proxy path stays fast |
| No durable audit trail for reconciliation | Kafka retention (72h default) + replay for gap-fill and dispute resolution |
| Auth stacks need sync DB — heavy coupling | We only have accounting ACKs — **async pipeline is the correct architecture** |
| Redis/DB as event bus doesn't scale for IoT TPS and multi-subscriber fan-out | Kafka is built for ordered, partitioned, high-throughput event streams |

### Concrete flow in this deployment

1. TRex / `radload.py` (or live NAS) sends RADIUS **Accounting-Request** UDP to APISIX stream LB on port **1813**.
2. APISIX forwards the **same UDP datagram** (unchanged payload) to `radius-proxy:1813`.
3. `radius-proxy` (FreeRADIUS + `rlm_kafka`) ACKs with **Accounting-Response** and publishes JSON to Kafka topic `radius-accounting-events`.
4. Per-APN enterprise deployments (`ola-electric-data`, `ather-motors-data`, `jiociot2-data`) consume from Kafka and filter by `Called-Station-Id` / `apn` in the JSON.

There is **no direct hop** to enterprise backends in this mode — enterprises receive data from Kafka, not from a second proxy leg.

### Why this matters for IoT AAA Proxy

IoT devices generate **continuous accounting**, not login events. Session start/stop and interim updates are the source of truth for:

- Usage-based billing per APN (`OLA.Electric`, `Ather.Motors`, `JIOCIOT2`)
- Per-device traffic accounting (IPv6 prefix / interface-id from PCAP profile)
- Capacity planning (Grafana `kafka-accounting` + `radius-aaa-operations` dashboards)

Without Kafka, those records live only in FreeRADIUS detail logs or synchronous backend hops — hard to scale, hard to replay, hard to share. **Kafka turns accounting responses from ephemeral UDP ACKs into a durable, fan-out event stream** — which is exactly what an accounting-only AAA proxy needs.

---

## Registry and image summary

| Image | Repository | Tag |
|-------|------------|-----|
| FreeRADIUS base | `devopsartifact.jio.com/docker-virtual-all/freeradius/freeradius-server` | `latest` |
| FreeRADIUS + Kafka | `devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka` | `3.2.4-kafka` |
| Docker Hub (push target) | `docker.io/sandy007x/freeradius-kafka` | `3.2.4-kafka` |
| APISIX | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix` | `3.11` |
| Kafka broker + APN consumers | `devopsartifact.jio.com/docker-virtual-all/bitnamilegacy/kafka` | `3.9.0` |
| Grafana | `devopsartifact.jio.com/docker-virtual-all/grafana/grafana` | `10.0.3` |
| radius-load (minikube) | `sandy007x/radius-load` | `minikube` / `1.0.0` |

---

## Quick deploy reference

```bash
# Build images (amd64)
./scripts/build-freeradius-kafka.sh
./scripts/build-radius-load.sh
docker push docker.io/sandy007x/freeradius-kafka:3.2.4-kafka
docker push docker.io/sandy007x/radius-load:1.0.0

# Deploy prod (namespace from values.yaml)
./scripts/deploy.sh

# Minikube (umbrella chart)
./minikube-helm-charts/deploy.sh
PPS=10 REPEAT=5 ./minikube-helm-charts/run-radius-load.sh

# Optional: TRex on bare metal (legacy host load)
python3 /opt/trex/v3.06/radload.py --pps 500 --duration 300
```

---

## Exact data transfer path (APISIX LB → Kafka → APN clients)

This section answers: *when I hit the APISIX load balancer, how does data move through the stack, and how are Kafka modules used?*

### End-to-end diagram

```mermaid
sequenceDiagram
    participant Gen as TRex / radload.py pod
    participant LB as apisix-radius-lb :1813 UDP
    participant APX as APISIX stream proxy
    participant FR as radius-proxy (freeradius-kafka)
    participant K as Kafka radius-kafka:9092
    participant OLA as ola-electric-data
    participant ATH as ather-motors-data

    Gen->>LB: UDP RADIUS Accounting-Request (code=4)
    LB->>APX: kube proxy to APISIX pod
    APX->>FR: stream route upstream radius-proxy:1813
    FR->>Gen: UDP Accounting-Response (code=5) ACK
    Note over FR: accounting { kafka } in sites-enabled/default
    FR->>K: rlm_kafka produce JSON keyed by Acct-Unique-Session-Id
    K-->>OLA: consumer group ola-electric-apn-consumer
    K-->>ATH: consumer group ather-motors-apn-consumer
    Note over OLA,ATH: shell filter on "apn":"OLA.Electric" etc.
```

### Step 1 — Traffic generation hits APISIX

| Source | Target in minikube | Target in prod |
|--------|-------------------|----------------|
| `trex-radius-load` pod | `apisix-radius-lb.freeradius.svc.cluster.local:1813` | Same pattern in `freeradius` namespace |
| `radload.py` bare metal | IPv6 LB in front of APISIX (from PCAP) | APISIX `hostNetwork` + stream listener |

The generator sends **UDP port 1813** payloads. Each datagram is a RADIUS **Accounting-Request** (code 4) with attributes including:

- `User-Name`, `Called-Station-Id` (APN: `OLA.Electric`, `Ather.Motors`, `JIOCIOT2`)
- `Acct-Status-Type` (Start=1, Stop=2, Interim-Update=3)
- `Acct-Session-Id`, 3GPP VSAs, framed IPv6 prefix (PCAP-realistic profile)

Shared secret: `testing123` (matches `clients.conf` on `radius-proxy`).

### Step 2 — APISIX stream load balancer (no HTTP, no Lua on the hot path)

APISIX runs in **stream mode** only for RADIUS. Config (`helm/.../apisix-route.yaml`):

- **Stream route** `id: 1` listens on **server_port 1813** (UDP).
- **Upstream** `id: 1` points to `radius-proxy.<namespace>.svc.cluster.local:1813` (round-robin).
- Service **`apisix-radius-lb`** exposes port 1813/UDP (NodePort in minikube, hostNetwork in prod).

APISIX does **not** parse RADIUS. It is a **transparent UDP reverse proxy** — the RADIUS packet bytes are forwarded as-is. Optional `radius-traffic-metrics` plugin (when scaling is enabled) counts packets for autoscaling; it does not alter accounting records.

### Step 3 — radius-proxy (only component using freeradius-kafka image)

Deployment: `helm/.../kafka/radius-proxy.yaml`

| Property | Value |
|----------|-------|
| Image | `sandy007x/freeradius-kafka:3.2.4-kafka` (prod: Jio virtual-all mirror) |
| Role | Accounting-only FreeRADIUS listener on **1813/UDP** |
| Kafka integration | Vendored **`rlm_kafka`** C module (thebinary/rlm_kafka) |

FreeRADIUS processing (`radius-proxy-config.yaml`):

1. **preacct** — `preprocess`, `acct_unique`, `suffix`, `files`
2. **accounting** — **`kafka`** module runs here, then `attr_filter.accounting_response`
3. Returns **Accounting-Response** to the client immediately after publish attempt

The proxy does **not** forward accounting directly to enterprise backends in this mode.

### Step 4 — How rlm_kafka / Kafka module is used

Two config layers:

**A. Module definition** (`kafka-config.yaml` → mounted as `mods-enabled/kafka`):

```text
kafka {
  bootstrap-servers = "radius-kafka.<namespace>.svc.cluster.local:9092"
  topic = "radius-accounting-events"
  $INCLUDE mods-config/kafka/messages.conf
}
```

**B. Message templates** (`messages.conf` in same ConfigMap) — JSON per `Acct-Status-Type`:

| Acct-Status-Type | JSON `status` field | Key fields |
|------------------|---------------------|------------|
| Start | `start` | `apn`, `username`, `called_station`, `session_id`, `nas_ipv6`, `framed_ip` |
| Interim-Update | `interim` | `apn`, `username`, `session_id`, `session_time` |
| Stop | `stop` | `apn`, `username`, `session_id`, `session_time`, `input_octets`, `output_octets` |

`rlm_kafka` uses **`Acct-Unique-Session-Id`** as the Kafka message key for ordering per session.

**C. In-cluster broker** (`kafka/kafka.yaml`): Bitnami Kafka deployment, topic `radius-accounting-events`, 72h retention, 3 partitions.

### Step 5 — OLA / Ather / JIOCIOT2 “APN clients” — which Docker image?

**Important:** OLA and Ather enterprise deployments do **NOT** use the `freeradius-kafka` image.

| Deployment | Image | What it actually runs |
|------------|-------|----------------------|
| `radius-proxy` | **`freeradius-kafka`** | FreeRADIUS + **rlm_kafka publisher** |
| `ola-electric-data` | **`bitnamilegacy/kafka:3.9.0`** | `kafka-console-consumer.sh` + shell filter for `OLA.Electric` |
| `ather-motors-data` | **`bitnamilegacy/kafka:3.9.0`** | Same, filter for `Ather.Motors` |
| `jiociot2-data` | **`bitnamilegacy/kafka:3.9.0`** | Same, filter for `JIOCIOT2` |

Template: `helm/.../kafka/enterprise-consumers.yaml`

Each enterprise pod:

1. Subscribes to topic `radius-accounting-events` with its own **consumer group** (`ola-electric-apn-consumer`, etc.).
2. Reads **all** messages on the topic (Kafka does not filter by APN at the broker).
3. **Client-side filter** in `consume.sh` prints only lines matching `"apn":"<APN>"` or `"called_station":"<APN>"`.

In production, these consumer deployments stand in for each enterprise’s billing/analytics pipeline. You would replace the `kafka-console-consumer` shell with a real application (Flink, Spark, custom microservice) using the same consumer group and JSON schema — still **not** FreeRADIUS.

### Quick verification commands (minikube)

```bash
# 1. Deploy stack
./minikube-helm-charts/deploy.sh

# 2. Run load via radius-load Deployment (hits APISIX LB)
./minikube-helm-charts/run-radius-load.sh

# 3. aaa-server cleartext vs enterprise masked logs
kubectl logs -n freeradius deploy/aaa-server --tail=15 | grep User-Name
kubectl logs -n freeradius deploy/ather-motors-data --tail=15 | grep User-Name

# 4. Direct smoke test (bypasses APISIX, hits aaa-server)
kubectl run radtest -n freeradius --rm -i --restart=Never \
  --image=freeradius/freeradius-server:latest --image-pull-policy=IfNotPresent -- \
  sh -c 'echo "User-Name=test, Acct-Status-Type=Start, Called-Station-Id=Ather.Motors, Acct-Session-Id=smoke-1, NAS-IP-Address=127.0.0.1" | radclient aaa-server:1813 acct testing123'
```

---

## Files added / removed (summary)

**Added:** `freeradius/`, `scripts/build-freeradius-kafka.sh`, `scripts/deploy.sh`, `scripts/install-trex-load.sh`, `trex/radload.py`, `trex/trex_cfg.yaml`, `trex/trex_cfg.minikube.yaml`, `minikube-helm-charts/`, Kafka/Grafana/APISIX templates, dashboard JSONs, Lua metric plugins, this reference doc.

**Removed:** Redis artifacts, dummy FreeRADIUS trees, legacy proxy samples, split TRex scripts (`trex_radius_runner.py`, `radius_packet_profile.py`, `pcap_profile.json`, `extract_pcap_profile.py`, `pcap_replay.sh`), large TRex report/capture clutter, redundant README/architecture markdown.

**Net:** ~6,800 lines added, ~16,400 lines removed (mostly deleted generated reports and docs).

---

## FAQs for reporting / architecture review

### Q1. Why did `python3 radload.py` fail with `ModuleNotFoundError: radius_packet_profile`?

**A:** The TRex host had only `radload.py` copied to `/opt/trex/v3.06/`, but the script previously depended on a separate `radius_packet_profile.py` module in the same directory. **Fix:** all logic is now merged into a single `radload.py` with a built-in PCAP profile. Run `./scripts/install-trex-load.sh` to deploy the one file.

---

### Q2. Why can't we replace the Kafka consumer Docker image with the `freeradius-kafka` image?

**A:** They do opposite jobs and contain different runtimes.

| Image | Role | What it runs |
|-------|------|--------------|
| `freeradius-kafka:3.2.4-kafka` | **Producer** (hot path) | FreeRADIUS daemon on UDP 1812/1813; `rlm_kafka` **publishes** accounting JSON to Kafka |
| `bitnamilegacy/kafka:3.9.0` | **Consumer** (cold path) | `kafka-console-consumer.sh` **reads** from Kafka topic |

`rlm_kafka` is a producer-only C module — it writes to a topic; it does not subscribe, filter by consumer group, or forward to enterprise backends. The `freeradius-kafka` image has no `kafka-console-consumer.sh`. Running FreeRADIUS in consumer pods would waste resources, open unnecessary UDP ports, and couple enterprise delivery to the wrong runtime.

**Correct model:** one producer image (`freeradius-kafka`) + separate consumer images/apps per enterprise.

---

### Q3. Is APN-based data filtering working with the Kafka consumer pods?

**A:** **Yes, for demo/validation** — filtering works client-side in each consumer pod.

**Flow:**

1. TRex sends `Called-Station-Id` = `OLA.Electric` / `Ather.Motors` / `JIOCIOT2` (RADIUS attribute 30).
2. `radius-proxy` publishes JSON to topic `radius-accounting-events` with `"apn"` and `"called_station"` fields.
3. Each enterprise pod (`ola-electric-data`, `ather-motors-data`, `jiociot2-data`) runs its own consumer group and a shell script that **keeps only lines matching its APN**, then logs them.

| Pod | Consumer group | APN filter |
|-----|----------------|------------|
| `ola-electric-data` | `ola-electric-apn-consumer` | `OLA.Electric` |
| `ather-motors-data` | `ather-motors-apn-consumer` | `Ather.Motors` |
| `jiociot2-data` | `jiociot2-apn-consumer` | `JIOCIOT2` |

**Verify:**

```bash
kubectl logs -f deploy/ola-electric-data -n freeradius
kubectl logs -f deploy/ather-motors-data -n freeradius
```

During TRex load you should see JSON like `{"apn":"OLA.Electric","status":"start",...}` only in the matching pod.

**Caveats (important for production discussion):**

- Filtering is **after** Kafka delivery (grep in shell), not broker-level routing.
- All consumer groups read the **full topic**; each discards non-matching messages (~66% waste with 3 APNs).
- Output today goes to **pod logs only** — not yet pushed to OLA/Ather billing APIs.
- Production should move to partition-key routing, separate topics per APN, or proper consumer apps (Python/Go/Flink).

---

### Q4. What problem does Kafka solve here — why not send directly to enterprise backends?

**A:** RADIUS accounting is high-volume, fire-and-forget UDP. Enterprises (billing, analytics, data lake) consume at different speeds and may be down temporarily.

| Without Kafka | With Kafka |
|---------------|------------|
| Proxy blocked or records dropped if backend is slow/down | Proxy stays fast; events buffered in Kafka (72h retention) |
| Each new consumer needs RADIUS plumbing changes | One topic; many independent consumer groups |
| No replay for disputes or gap-fill | Replay from Kafka retention window |
| Hard to fan out to multiple teams | Same event stream for billing, ops, fraud, lake |

---

### Q5. Is this an authentication (Access-Request) solution or accounting only?

**A:** **Accounting only.** The stack and TRex profile generate `Accounting-Request` (Start/Stop). FreeRADIUS returns `Accounting-Response` (ACK). There is no subscriber auth DB lookup, accept/reject policy, or Access-Request load in the current profile. `authorize` in `radius-proxy` is configured to `Auth-Type := Accept` as a passthrough stub.

---

### Q6. How do we scale this stack?

| Layer | Scale lever |
|-------|-------------|
| Ingress | APISIX replicas + optional TPS-based scaling plugin |
| RADIUS proxy | `radius-proxy` Deployment replicas (Helm `freeradius.stack.proxy.replicas`) |
| Event bus | Kafka partitions (default 3), broker resources |
| Per enterprise | Independent consumer deployments per APN in `values.yaml` `kafka.enterprises` |
| Load test | TRex `radload.py --pps` (default 500 TPS, 6 streams × 256 IDs) |

Hot path (UDP → ACK) and cold path (Kafka → enterprise) scale independently.

---

### Q7. What images are used and where?

| Component | Image | Purpose |
|-----------|-------|---------|
| APISIX | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11` | UDP :1813 stream LB to `aaa-server` |
| aaa-server | `sandy007x/freeradius-kafka:3.2.4-kafka` | RADIUS + Kafka producer (`rlm_kafka`) |
| kafka-broker | `bitnamilegacy/kafka:3.9.0` | In-cluster event bus |
| Enterprise consumers | `bitnamilegacy/kafka:3.9.0` | Per-APN Kafka readers + masked stdout |
| radius-load (minikube) | `sandy007x/radius-load` | radclient load generator (optional Helm `loadGenerator`) |
| Grafana | `grafana/grafana:10.0.3` | Operational dashboards |

Cluster pull path: `devopsartifact.jio.com/docker-virtual-all/...`

---

### Q8. What is the end-to-end traffic path during a load test?

```
radius-load (radclient in minikube) or radload.py on bare-metal TRex host
  → APISIX NodePort/LB (:1813 UDP)
    → aaa-server pods (FreeRADIUS + rlm_kafka, cleartext detail logs)
      → kafka-broker topic: radius-accounting-events (cleartext JSON)
        → ola-electric-data / ather-motors-data / jiociot2-data
            → filter by APN → mask PII → masked pod logs
      → Accounting-Response UDP ACK back toward source
```

Grafana dashboards: `radius-aaa-operations`, `kafka-accounting`, `apisix-scaling`.

Enterprise log masking: [masking-account-info.md](masking-account-info.md).

---

### Q9. What is production-ready vs placeholder today?

| Ready | Placeholder / next step |
|-------|-------------------------|
| RADIUS ingress via APISIX | — |
| Async publish to Kafka + full session/event accounting (Start/Interim/Stop with octets) | — |
| Multi-sink egress (log / http/https / radius fanout) per enterprise (2.8) | Real billing API clients (instead of curl) |
| CDR generation + correlation (Start+Interim+Stop → complete records) + local storage (2.7) | sFTP push hardening, CSV/ASN.1 formats, retention policies |
| Direct RADIUS fanout from aaa-server (home_server + replicate) | — |
| Enterprise APN log PII masking | Kafka topic and `aaa-server` logs still cleartext |
| Grafana observability | Alerting rules / on-call runbooks |
| Helm one-command deploy | CI/CD + prod secrets management |

---

### Q10. How do we deploy and roll back?

**Deploy:**

```bash
./scripts/build-freeradius-kafka.sh    # build proxy image
./scripts/deploy.sh                    # helm upgrade --install
./scripts/install-trex-load.sh         # TRex host only
```

**Roll back to pre-observability base:**

```bash
git checkout base-pre-observability -- .
```

Review diff before applying; destructive to current Kafka-mode layout.

---

### Q11. Why was Redis removed?

**A:** For this accounting-only async architecture, Redis added coupling without benefit. Session state is not required on the hot path — the valuable data is the accounting record, which now flows through Kafka. Multiple downstream systems subscribe without touching FreeRADIUS config.

---

### Q12. What PCAP/production realism is baked into the load test?

**A:** `radload.py` embeds attributes from `atp-42_23062022.pcap`:

- Dual-stack IPv6: `Framed-Interface-Id` (96) + `Framed-IPv6-Prefix` (97)
- 3GPP VSAs: SGSN `405861`, GGSN `405874`, RAT `405864`
- NAS-IPv6, PGW identifier, VLAN 392 (802.1Q)
- 3 APNs with production naming: `OLA.Electric`, `Ather.Motors`, `JIOCIOT2`
- Field engine randomizes IPv6 source suffix and UDP source port per packet

---

## Observability & Latency Feature (Prometheus for APISIX Accounting Ingress)

Added full Prometheus support (built-in APISIX prometheus stream plugin + optional self-hosted Prometheus deployment) specifically to expose **details of latency introduced by the proxy platform**.

### Why
- TRex / radload sends accounting records to apisix-radius-lb:1813.
- Need precise breakdown of time spent in APISIX (downstream + NGINX + Lua plugins) vs time to upstream (aaa-server).
- Follows the official APISIX latency model and the patterns used in the iperf reference deployments.

### What was added
- `apisix.prometheus.enabled` (default true): enables the `prometheus` stream plugin, sets `plugin_attr`, attaches to the 1813 route.
- Exporter on port 9091 serving `/apisix/prometheus/metrics`.
- New files:
  - `templates/monitoring/prometheus-config.yaml`
  - `templates/monitoring/prometheus.yaml` (Deployment + Service)
- `PodMonitor` updated to scrape both custom `/radius/metrics` and the standard prometheus path.
- Grafana defaults to APISIX's own Prometheus endpoint (:9091) for latency metrics. Optional self-hosted Prometheus or thanos still supported.
- Enhanced access logs (`$upstream_connect_time` + Lua lines).
- New dedicated doc: `docs/observability-prometheus-and-latency.md`.

### Configuration
See values.yaml (apisix.prometheus + top-level prometheus) and the new observability doc.

### Rollback note
This is additive; disabling `apisix.prometheus.enabled` and `prometheus.enabled` returns to previous behavior.

**Related reference used:**
`iperf-reference/iperf/helm-jioblaze/jioblaze-2/charts/apisix/templates/cm-apisix-config-*.yaml` and route config.