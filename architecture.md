# IoT AAA Proxy — Architecture

RADIUS **Accounting-only** stack with async event delivery via Kafka. Namespace default: `freeradius`.

---

## End-to-end data flow (with Kafka)

```mermaid
flowchart TB
    subgraph source["Traffic source"]
        TRex["TRex / NAS / PGW<br/>radload.py on indrahost"]
    end

    subgraph ingress["Ingress layer"]
        LB["apisix-radius-lb<br/>LoadBalancer :1813/UDP IPv6"]
        APISIX["APISIX stream proxy<br/>round-robin upstream"]
    end

    subgraph hotpath["Hot path — synchronous UDP"]
        RP["radius-proxy pods<br/>freeradius-kafka:3.2.4-kafka<br/>UDP :1813"]
        FR["FreeRADIUS accounting section"]
        RLM["rlm_kafka module<br/>PRODUCER"]
    end

    subgraph bus["Event bus — asynchronous"]
        K["radius-kafka:9092<br/>topic: radius-accounting-events<br/>3 partitions · 72h retention"]
    end

    subgraph coldpath["Cold path — per-APN consumers"]
        OLA["ola-electric-data<br/>group: ola-electric-apn-consumer<br/>filter: OLA.Electric"]
        ATH["ather-motors-data<br/>group: ather-motors-apn-consumer<br/>filter: Ather.Motors"]
        JIO["jiociot2-data<br/>group: jiociot2-apn-consumer<br/>filter: JIOCIOT2"]
    end

    subgraph observe["Observability"]
        G["Grafana dashboards<br/>AAA ops · Kafka · APISIX · TRex"]
    end

    TRex -->|"Accounting-Request UDP"| LB
    LB --> APISIX
    APISIX -->|"stream route → radius-proxy:1813"| RP
    RP --> FR
    FR -->|"parse RADIUS attrs"| RLM
    RLM -->|"JSON publish (librdkafka)"| K
    FR -->|"Accounting-Response UDP ACK"| APISIX
    APISIX --> TRex

    K -->|"read full topic"| OLA
    K -->|"read full topic"| ATH
    K -->|"read full topic"| JIO

    OLA -->|"matched APN → pod logs<br/>(future: billing API)"| OLA_OUT["OLA Electric backend"]
    ATH --> ATH_OUT["Ather Motors backend"]
    JIO --> JIO_OUT["JIOCIOT2 backend"]

    RP -.-> G
    APISIX -.-> G
    K -.-> G
```

---

## Kafka accounting pipeline (detail)

```mermaid
sequenceDiagram
    participant C as Client (TRex / NAS)
    participant A as APISIX :1813
    participant P as radius-proxy
    participant FR as FreeRADIUS
    participant K as rlm_kafka
    participant B as Kafka broker
    participant T as topic radius-accounting-events
    participant E as Enterprise consumer pod

    C->>A: Accounting-Request (UDP)<br/>Acct-Status-Type Start/Stop<br/>Called-Station-Id = APN
    A->>P: Forward UDP (round-robin)
    P->>FR: Receive on :1813
    FR->>FR: preacct: preprocess, acct_unique
    FR->>K: accounting { kafka }
    K->>K: Build JSON from RADIUS attrs<br/>key = Acct-Unique-Session-Id
    K->>B: Produce message (acks=1)
    B->>T: Append to partition
    FR->>P: Accounting-Response ACK
    P->>A: UDP response
    A->>C: Accounting-Response

    Note over B,T: Hot path complete — client already has ACK

    E->>B: Subscribe (consumer group per APN)
    B->>E: Deliver all messages in topic
    E->>E: Filter: keep if apn == OLA.Electric / Ather.Motors / JIOCIOT2
    E->>E: Log (demo) or forward to enterprise (production)
```

---

## What travels on the wire

### 1. RADIUS ingress (UDP :1813)

| Field | Source | Used for |
|-------|--------|----------|
| `Acct-Status-Type` | Packet | start / stop / interim routing in `rlm_kafka` |
| `Called-Station-Id` | Packet (APN) | JSON `apn` and `called_station` — **APN filter key** |
| `User-Name` | Packet | JSON `username` |
| `Calling-Station-Id` | Packet | JSON `calling_station` (IMSI) |
| `Acct-Session-Id` | Packet | JSON `session_id`; Kafka message key |
| `NAS-IPv6-Address` | Packet | JSON `nas_ipv6` |
| `Framed-IP-Address` | Packet | JSON `framed_ip` |
| `Acct-Session-Time` / octets | Stop only | JSON usage counters |

### 2. Kafka message (JSON on `radius-accounting-events`)

**Start example:**

```json
{
  "apn": "OLA.Electric",
  "status": "start",
  "username": "915753251234567@OLA.Electric",
  "called_station": "OLA.Electric",
  "calling_station": "915753251234567",
  "session_id": "240502000350EEEE00103331A1B2C3D4E5",
  "nas_ipv6": "240502000350eeee0010197600000001",
  "framed_ip": "10.x.x.x"
}
```

**Stop example** adds `session_time`, `input_octets`, `output_octets`.

Message key: `Acct-Unique-Session-Id` (ordering per session within a partition).

### 3. Consumer-side APN fan-out (current)

All three enterprise deployments read the **same topic** with **different consumer groups**. Each pod runs a shell filter:

```
if JSON contains "apn":"OLA.Electric" → keep and log
else → discard
```

| Deployment | Consumer group | APN |
|------------|----------------|-----|
| `ola-electric-data` | `ola-electric-apn-consumer` | `OLA.Electric` |
| `ather-motors-data` | `ather-motors-apn-consumer` | `Ather.Motors` |
| `jiociot2-data` | `jiociot2-apn-consumer` | `JIOCIOT2` |

---

## Component roles

| Component | Image | Protocol | Role |
|-----------|-------|----------|------|
| TRex `radload.py` | — (Python on host) | UDP 1813 | Generates PCAP-realistic accounting load |
| APISIX | `apache/apisix:3.11.0-debian` | UDP 1813 stream LB | Distributes ingress to `radius-proxy` replicas |
| `radius-proxy` | `sandy007x/freeradius-kafka:3.2.4-kafka` | UDP 1812/1813 | RADIUS proxy + **Kafka producer** (`rlm_kafka`) |
| `radius-kafka` | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | Durable event bus |
| Enterprise consumers | `bitnamilegacy/kafka:3.9.0` | TCP 9092 | **Kafka consumer** — APN filter (demo: logs) |
| Grafana | `grafana/grafana:10.0.3` | HTTP | Dashboards for ops and load test |

---

## Hot path vs cold path

```mermaid
flowchart LR
    subgraph hot["Hot path — milliseconds"]
        H1["UDP in"] --> H2["FreeRADIUS"] --> H3["rlm_kafka enqueue"] --> H4["UDP ACK out"]
    end

    subgraph cold["Cold path — seconds to hours"]
        C1["Kafka buffer"] --> C2["Consumer groups"] --> C3["APN filter"] --> C4["Enterprise / billing"]
    end

    H2 -.->|"async produce"| C1
```

- **Hot path** must stay fast: NAS/TRex gets `Accounting-Response` without waiting for Kafka or enterprise systems.
- **Cold path** decouples downstream: billing, analytics, and data lake read at their own rate; Kafka retains events for 72 hours for replay.

---

## Why Kafka sits in the middle

| Without Kafka | With Kafka |
|---------------|------------|
| Proxy blocked if enterprise is slow | Proxy publishes and ACKs immediately |
| One backend per RADIUS hop | Many consumer groups on one topic |
| No replay after delivery | 72h retention + consumer offset replay |
| Hard to add new APN consumer | Add deployment + consumer group in Helm |

---

## Deploy layout (Kubernetes)

```
namespace: freeradius
├── apisix-radius-lb          (LoadBalancer → APISIX pods)
├── radius-proxy              (FreeRADIUS + rlm_kafka, 2 replicas)
├── radius-kafka              (Bitnami Kafka broker)
├── ola-electric-data         (Kafka consumer)
├── ather-motors-data         (Kafka consumer)
├── jiociot2-data             (Kafka consumer)
└── grafana                   (dashboards)
```

Helm chart: `helm/radius-apisix/`  
Kafka templates: `helm/radius-apisix/templates/kafka/`

---

## Related docs

- `changes_done_reference.md` — delta log, manager FAQs
- `ntpsec-setup/README.md` — NTS time server (separate from RADIUS/Kafka path)
- `trex/radload.py` — single-file TRex load generator