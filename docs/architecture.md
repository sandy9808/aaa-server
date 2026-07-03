# IoT AAA Proxy — Architecture

RADIUS **Accounting-only** stack with async event delivery via Kafka. Default namespace: `freeradius`.

---

## End-to-end data flow

```mermaid
flowchart TB
    subgraph source["Traffic source"]
        LOAD["radius-load / NAS / PGW<br/>radclient or live accounting"]
    end

    subgraph ingress["Ingress layer"]
        LB["apisix-radius-lb<br/>:1813/UDP"]
        APISIX["APISIX stream proxy<br/>round-robin upstream"]
    end

    subgraph hotpath["Hot path — synchronous UDP"]
        AAA["aaa-server pods<br/>freeradius-kafka:3.2.4-kafka<br/>UDP :1813"]
        FR["FreeRADIUS accounting section"]
        RLM["rlm_kafka module<br/>PRODUCER"]
        DETAIL["detail module → stdout<br/>cleartext ops logs"]
    end

    subgraph bus["Event bus — asynchronous"]
        K["kafka-broker:9092<br/>topic: radius-accounting-events<br/>3 partitions · 72h retention"]
    end

    subgraph coldpath["Cold path — per-APN (Kafka consumers + DW)"]
        OLA_K["ola-electric-data-consumer<br/>(Kafka consumer + sinks)"]
        ATH_K["ather-motors-data-consumer"]
        JIO_K["jiociot2-data-consumer"]
        DW["postgres + warehouse-writer<br/>(Data Warehouse: events + sessions)"]
        MASK["format-accounting-detail.sh<br/>mask PII at print time"]
    end

    subgraph observe["Observability"]
        G["Grafana dashboards<br/>AAA ops · Kafka · APISIX"]
        P["Prometheus (OpenShift thanos or self-hosted)<br/>APISIX built-in + custom /radius/metrics<br/>Latency breakdown for proxy"]
    end

    LOAD -->|"Accounting-Request UDP"| LB
    LB --> APISIX
    APISIX -->|"stream route → aaa-server:1813"| AAA
    AAA --> FR
    FR --> DETAIL
    FR -->|"parse RADIUS attrs"| RLM
    RLM -->|"JSON publish (cleartext)"| K
    FR -->|"Accounting-Response UDP ACK"| APISIX
    APISIX --> LOAD

    K --> OLA_K
    K --> ATH_K
    K --> JIO_K
    K --> DW

    OLA_K --> MASK
    ATH_K --> MASK
    JIO_K --> MASK
    MASK -->|"masked kubectl logs / sinks"| OLA_OUT["Enterprise / partner view"]
    DW -->|"SQL queries (events, sessions, aggregates)"| DW_OUT["Analytics / DW consumers"]

    AAA -.-> G
    APISIX -.-> G
    APISIX -.-> P
    K -.-> G
    DW -.-> G
    G -.-> P
```

---

## Kafka accounting pipeline (detail)

```mermaid
sequenceDiagram
    participant C as Client (radius-load / NAS)
    participant A as APISIX :1813
    participant S as aaa-server
    participant FR as FreeRADIUS
    participant K as rlm_kafka
    participant B as kafka-broker
    participant T as topic radius-accounting-events
    participant E as Enterprise consumer pod

    C->>A: Accounting-Request (UDP)
    A->>S: Forward UDP (round-robin)
    S->>FR: Receive on :1813
    FR->>FR: preacct: preprocess, acct_unique
    FR->>FR: accounting { detail, kafka }
    FR->>K: Build JSON from RADIUS attrs
    K->>B: Produce message (acks=1)
    B->>T: Append to partition
    FR->>S: Accounting-Response ACK
    S->>A: UDP response
    A->>C: Accounting-Response

    Note over B,T: Hot path complete — client already has ACK

    E->>B: Subscribe (consumer group per APN)
    B->>E: Deliver messages
    E->>E: Filter by apn / called_station
    E->>E: format_accounting_detail + mask PII → stdout
```

---

## What travels on the wire

### 1. RADIUS ingress (UDP :1813)

| Field | Source | Used for |
|-------|--------|----------|
| `Acct-Status-Type` | Packet | start / stop / interim routing in `rlm_kafka` |
| `Called-Station-Id` | Packet (APN) | JSON `apn` — **APN filter key** (never masked in enterprise logs) |
| `User-Name` | Packet | JSON `username` |
| `Calling-Station-Id` | Packet | JSON `calling_station` (IMSI) |
| `Acct-Session-Id` | Packet | JSON `session_id`; Kafka message key |
| `NAS-IP-Address` | Packet or `Packet-Src-IP-Address` fallback | JSON `nas_ip` (often APISIX pod IP when proxied) |
| `NAS-IPv6-Address` | Packet | JSON `nas_ipv6` |
| `Framed-IP-Address` | Packet | JSON `framed_ip` |
| `Acct-Session-Time` / octets | Interim + Stop | JSON usage counters (now also on Interim-Update for event-based accounting) |
| `3GPP-Charging-Id` | Packet | Session correlation with `Acct-Session-Id` |
| `3GPP-RAT-Type`, `Framed-IPv6-Prefix` etc. | Packet | QoS / event context in Kafka + CDRs |

### 2. Kafka message (JSON on `radius-accounting-events`)

Cleartext on the topic. Example **start**:

```json
{
  "apn": "OLA.Electric",
  "status": "start",
  "username": "915753253000087@OLA.Electric",
  "called_station": "OLA.Electric",
  "calling_station": "915753253000087",
  "session_id": "240502000350EEEE0010333100000001003F47CA",
  "charging_id": "12345678",
  "nas_ip": "10.244.0.138",
  "nas_ipv6": "2405:200:350:eeee:10:1976:0:1",
  "framed_ip": "10.85.0.235",
  "framed_ipv6_prefix": "2001:db8::/64",
  "rat_type": "6"
}
```

**Interim-Update** and **Stop** now also carry `input_octets`, `output_octets`, `session_time` (for volume/time/QoS event records and CDR aggregation).
```json
{ ..., "status": "interim", "session_time": 120, "input_octets": 12345, "output_octets": 67890, ... }
```

Message key: `Acct-Unique-Session-Id`.

### 3. Enterprise consumer output (masked at source)

PII masking (User-Name, Calling-Station-Id, NAS/Framed IPs) is implemented at **aaa-server** FreeRADIUS config (`update request` before `kafka` and detail modules). Masked values flow into Kafka topic and all downstream consumers. APN (Called-Station-Id) is never masked. See [masking-account-info.md](masking-account-info.md) for config and verification.

Delivery to external customers is handled via:
- Kafka consumers with configurable `sinks` (log, http/https, radius replay)
- Postgres data warehouse for historical/analytical access
- Optional direct RADIUS fanout from the aaa-server

Each enterprise can declare multiple **sinks** for protocol-flexible distribution (2.8):
- `log` (masked stdout — default)
- `http` / `https` (POST JSON to REST APIs)
- `radius` (replay as Accounting-Request via radclient)

A separate `cdr-processor` deployment (when `cdr.enabled`) correlates Start/Interim/Stop into complete session CDRs (2.7 Phase 2: local storage + sFTP export) and writes them locally.

| Deployment | Consumer group | APN |
|------------|----------------|-----|
| `ola-electric-data` | `ola-electric-apn-consumer` | `OLA.Electric` |
| `ather-motors-data` | `ather-motors-apn-consumer` | `Ather.Motors` |
| `jiociot2-data` | `jiociot2-apn-consumer` | `JIOCIOT2` |
| `cdr-processor` | `cdr-correlator` | (all — correlates for CDRs) |

---

## Component roles

| Component | Image | Protocol | Role |
|-----------|-------|----------|------|
| `radius-load` | `sandy007x/radius-load` | UDP 1813 (client) | Minikube load: radclient + PCAP-derived attributes |
| APISIX | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11` | UDP 1813 stream LB | Distributes ingress to `aaa-server` replicas |
| `aaa-server` | `sandy007x/freeradius-kafka:3.2.4-kafka` | UDP 1812/1813 | RADIUS + **Kafka producer** (`rlm_kafka`) + optional direct RADIUS fanout |
| `kafka-broker` | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Durable event bus |
| Enterprise consumers | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Per-APN: Kafka consumer + multi-sink dispatch (log/http/radius) |
| `cdr-processor` | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Session correlator (Start+Interim+Stop → complete CDRs) + local file + sFTP |
| `postgres` + `warehouse-writer` | bitnamilegacy/postgresql + python | TCP 5432 | **Data Warehouse**: raw `accounting_events` + correlated `sessions`. Continuous Python loop consumes Kafka and performs batched inserts (supports session+event accounting, interim updates, multi-customer queries) |
| Grafana | `grafana/grafana:10.0.3` | HTTP | Ops dashboards |
| Prometheus (optional self-hosted) | `devopsartifact.jio.com/docker-virtual-all/prometheus/prometheus` | HTTP | Optional dedicated scraper (only if `prometheus.enabled: true`); APISIX serves the latency metrics directly on :9091 by default |

---

## Hot path vs cold path

- **Hot path** (milliseconds): UDP in → FreeRADIUS → `rlm_kafka` publish + ACK out. Client does not wait for downstream consumers.
- **Cold path** (async): Kafka buffer → consumer groups → multi-sink dispatch (log / HTTP REST / RADIUS replay) or `cdr-processor` (correlates sessions into CDRs written locally + sFTP).

## Current End-to-End Data Flow (Kafka primary)

1. Source sends **UDP** Accounting-Request (port 1813).
2. APISIX LB → aaa-server:1813 (UDP).
3. aaa-server FreeRADIUS receives UDP, runs `preacct` + `accounting { detail, kafka }`, applies masking, publishes the JSON record to Kafka, and immediately ACKs the client.
4. (Optional) If `freeradius.egress.radiusDestinations` is set, packets are also replicated using the `replicate` module.
5. Kafka consumers (independent per enterprise) read events, apply any per-customer filters, and forward to the configured sinks.

The `aaa-server` Deployment runs a single FreeRADIUS container.

See [docs/deployment-guide.md](deployment-guide.md) for full steps.

---

## Postgres Data Warehouse

The Postgres DW provides structured, queryable storage for all accounting records:

- `accounting_events`: Append-only fact table for every Start/Interim/Stop record.
  - Captures full session-based (Start/Interim/Stop) and event-based accounting (volume, time, QoS changes carried in Interim-Updates).
  - Includes operator-defined interim intervals (`interim_interval` from Acct-Interim-Interval).
  - Typed columns for octets/packets + `raw_json` for fidelity + 3GPP attrs.
- `sessions`: Correlated session state (Start → Interims → Stop). Updated live by the ingester. Acts as in-DB CDRs.
- `accounting_daily`: Daily aggregates per APN for fast analytics.

The `warehouse-writer` runs a continuous processing loop:
- Consumes from the same `radius-accounting-events` Kafka topic.
- High-TPS path: batched `COPY` into Postgres.
- Per-customer support via `allowedApns` (selection parameter).
- Retention pruning (configurable `retentionDays`).
- Also maintains session correlation.

This enables:
- Rich SQL queries for billing, analytics, per-customer views.
- Complements real-time Kafka sinks.

See `files/warehouse/sample_queries.sql` and `helm/radius-apisix/files/warehouse/README.md`.

## Why Kafka sits in the middle

Kafka enables the core requirements:
- Collect/process PGW subscriber records (session-based Start/Interim/Stop + event-based volume/time/QoS Interims)
- High TPS concurrent IoT sessions (decoupled async delivery)
- Simultaneous forwarding to multiple external customers based on configurable selection
- Per-customer filtering + customized record formats
- Durable feed into the Postgres Data Warehouse

| Without Kafka | With Kafka |
|---------------|------------|
| `aaa-server` blocked if enterprise is slow | Publish and ACK immediately |
| One backend per RADIUS hop | Many consumer groups on one topic |
| No replay after delivery | 72h retention + consumer offset replay |
| Hard to add new APN consumer | Add deployment + consumer group in Helm |
| Difficult per-customer filtering/selection | Consumer-side configurable selectors + filters per enterprise |

---

## Deploy layout (Kubernetes)

```
namespace: freeradius
├── apisix-radius-lb          (NodePort minikube / LoadBalancer prod)
├── aaa-server                (FreeRADIUS + rlm_kafka + optional RADIUS fanout)
├── kafka-broker              (Bitnami Kafka)
├── ola-electric-data-consumer (Kafka consumer + sinks)
├── ather-motors-data-consumer
├── jiociot2-data-consumer
├── cdr-processor             (session correlator → CDRs on dedicated PVC + optional sFTP)
├── postgres                  (optional Data Warehouse - StatefulSet)
├── warehouse-writer          (Kafka → Postgres ingester loop)
├── radius-load               (optional — minikube load generator)
├── grafana                   (dashboards — optional in minikube)
└── prometheus                (optional self-hosted; uses APISIX /radius/metrics + /apisix/prometheus/metrics)
    (defaults to APISIX :9091 Prometheus exporter for direct latency metrics)

Prometheus integration enables detailed measurement of **latency introduced by the APISIX proxy platform** for TRex-generated accounting records (see docs/observability-prometheus-and-latency.md).
```

Helm chart: `helm/radius-apisix/`  
Minikube umbrella: `minikube-helm-charts/`

---

## Related docs

| Doc | Purpose |
|-----|---------|
| [deployment-guide.md](deployment-guide.md) | Minikube and production deploy |
| [masking-account-info.md](masking-account-info.md) | Enterprise APN log masking |
| [changes_done_reference.md](changes_done_reference.md) | Delta log and FAQs |
| [minikube-helm-charts/README.md](minikube-helm-charts/README.md) | Local testing quick start |
| [ntpsec-setup/README.md](ntpsec-setup/README.md) | NTS time server (separate from RADIUS path) |
| [observability-prometheus-and-latency.md](observability-prometheus-and-latency.md) | Prometheus setup (OpenShift vs self-hosted) + APISIX latency metrics for accounting ingress |