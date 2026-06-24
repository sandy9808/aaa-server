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

    subgraph coldpath["Cold path — per-APN (Kafka consumers + mTLS receivers)"]
        OLA_K["ola-electric-data-consumer<br/>(Kafka consumer + sinks)"]
        OLA_M["ola-electric-data<br/>(mTLS: stunnel + socat + freeradius)"]
        ATH_K["ather-motors-data-consumer"]
        ATH_M["ather-motors-data"]
        JIO_K["jiociot2-data-consumer"]
        JIO_M["jiociot2-data"]
        MASK["format-accounting-detail.sh<br/>mask PII at print time"]
    end

    subgraph observe["Observability"]
        G["Grafana dashboards<br/>AAA ops · Kafka · APISIX"]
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

    OLA_K --> MASK
    ATH_K --> MASK
    JIO_K --> MASK
    MASK -->|"masked kubectl logs / sinks"| OLA_OUT["Enterprise / partner view"]

    # mTLS direct path (parallel to Kafka)
    AAA -.-> OLA_M
    AAA -.-> ATH_M
    AAA -.-> JIO_M
    OLA_M --> OLA_OUT
    ATH_M --> ATH_OUT
    JIO_M --> JIO_OUT

    AAA -.-> G
    APISIX -.-> G
    K -.-> G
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

Each enterprise APN pod now also runs stunnel + socat sidecars for secure outgoing RadSec (RADIUS) connections with mTLS (in addition to Kafka consumer + sinks for Phase 2 HTTPS/REST API egress). By default (stunnel.enabled=true):
- server secret (stunnel-server-certs) → /stunnel/server-certs (for enterprise listener)
- client secret (stunnel-client-certs) → /stunnel/client-certs (for aaa-server + enterprise outgoing)
Provide base64 in your values file (generate locally with openssl); chart templates create the Secrets. mTLS enforced. Self-signed for air-gapped. No kubectl needed.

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
| APISIX | `apache/apisix:3.11.0-debian` | UDP 1813 stream LB | Distributes ingress to `aaa-server` replicas |
| `aaa-server` | `sandy007x/freeradius-kafka:3.2.4-kafka` | UDP 1812/1813 | RADIUS + **Kafka producer** (`rlm_kafka`) + stunnel/socat sidecars for outgoing RadSec |
| `kafka-broker` | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Durable event bus |
| Enterprise APN pods | `bitnamilegacy/kafka:3.9.0` + stunnel/socat + freeradius | TCP 9092 + 1813 | Per-APN: Kafka consumer + stunnel/socat for secure outgoing + optional multi-sink |
| `cdr-processor` | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Session correlator (Start+Interim+Stop → complete CDRs) + local file + sFTP |
| `postgres` + `warehouse-writer` | bitnamilegacy/postgresql + python | TCP 5432 | **Data Warehouse**: raw `accounting_events` + correlated `sessions`. Continuous Python loop consumes Kafka and performs batched inserts (supports session+event accounting, interim updates, multi-customer queries) |
| Grafana | `grafana/grafana:10.0.3` | HTTP | Ops dashboards |

---

## Hot path vs cold path

- **Hot path** (milliseconds): UDP in → FreeRADIUS → `rlm_kafka` enqueue (+ stunnel/socat for secure outgoing RadSec) → UDP ACK out. Client does not wait for Kafka or downstream.
- **Cold path** (async): Kafka buffer → consumer groups → multi-sink dispatch (log / HTTP REST / RADIUS replay) or `cdr-processor` (correlates sessions into CDRs written locally + sFTP).

## Current End-to-End Data Flow (with UDP↔TCP + mTLS RadSec)

1. Source sends **UDP** Accounting-Request (port 1813).
2. APISIX LB → aaa-server:1813 (UDP).
3. aaa-server FreeRADIUS receives UDP, proxies accounting to local UDP 18130 (via home_server + Proxy-To-Realm = stunnel-out).
4. **socat** (aaa-server sidecar): `UDP4-LISTEN:18130,fork TCP4:127.0.0.1:18131` (UDP→TCP conversion for stunnel).
5. **stunnel** (aaa-server client): listens TCP 127.0.0.1:18131, initiates **mTLS** using client certs from `stunnel-client-certs` Secret mounted at /stunnel/client-certs, connects to target enterprise (e.g. ola-electric-data.<ns>.svc:1813).
6. **stunnel** (enterprise server `[radius-acct-in]`): listens [::]:1813 (or TCP), accepts mTLS (verifyChain + requireCert using server certs from `stunnel-server-certs` Secret at /stunnel/server-certs), forwards to TCP 127.0.0.1:18132.
7. **socat** (enterprise): `TCP4-LISTEN:18132,fork UDP4:127.0.0.1:1813` (TCP→UDP).
8. Enterprise FreeRADIUS receives UDP 1813 and processes it (detail, sinks).

Enterprise pods also run a stunnel client section (`[radius-out]`) for their own secure outgoing if needed.

**Note:** Internal loopback uses IPv4 127.0.0.1 + UDP4/TCP4 (to avoid container DNS resolution issues with [::1]). External listeners (e.g. enterprise stunnel accept) support IPv6. Separate Secrets (stunnel-server-certs, stunnel-client-certs) provide the mTLS material. Parallel Kafka async path always available.

See [docs/deployment-guide.md](deployment-guide.md) and [docs/minikube-helm-charts.md](../minikube-helm-charts.md) for full steps and cert details.

---

## Why Kafka sits in the middle

Kafka enables the core requirements:
- Collect/process PGW subscriber records (session-based Start/Interim/Stop + event-based volume/time/QoS Interims)
- High TPS concurrent IoT sessions (decoupled async delivery)
- Simultaneous forwarding to multiple external customers based on configurable selection
- Per-customer filtering + customized record formats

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
├── aaa-server                (FreeRADIUS + rlm_kafka + stunnel/socat mTLS fanout)
├── kafka-broker              (Bitnami Kafka)
├── ola-electric-data         (mTLS receiver: stunnel + socat + freeradius)
├── ola-electric-data-consumer (Kafka consumer + sinks)
├── ather-motors-data         (mTLS receiver)
├── ather-motors-data-consumer
├── jiociot2-data             (mTLS receiver)
├── jiociot2-data-consumer
├── cdr-processor             (session correlator → CDRs on dedicated PVC + optional sFTP)
├── radius-load               (optional — minikube load generator)
└── grafana                   (dashboards — optional in minikube)
```

Helm chart: `helm/radius-apisix/` (v0.7.0)  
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