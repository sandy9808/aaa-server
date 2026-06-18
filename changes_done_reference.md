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

## Commit history since base

| Commit | Summary |
|--------|---------|
| `2c5033b` | Scalable RADIUS AAA stack, PCAP-realistic TRex traffic, Grafana dashboards, APISIX metrics/scaling hooks |
| `bf722ed` | Ignore Python bytecode artifacts |
| `becc9e1` | Integrate `rlm_kafka`, remove Redis, simplify layout |
| `7cb39a7` | Fix `freeradius-kafka` amd64 Docker build, dual tags (`sandy007x` + Jio virtual-all) |
| *(pending)* | Add `namespace` key in values, this reference doc |

---

## What changed (by area)

### 1. Architecture

**Before (base):** TRex → APISIX → FreeRADIUS proxy → enterprise backends via stunnel/RadSec. No Kafka.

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

All stack deployments live under `helm/radius-apisix/templates/kafka/`. Stunnel/socat RadSec proxy path removed.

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
| Dummy/stunnel configs | Removed unused `et-dummy`, `proxy-dummy`, stunnel sample trees |

### 5. TRex load testing (`trex/`)

| Change | Detail |
|--------|--------|
| `trex_radius_runner.py` | Rewritten for production-realistic accounting at 500 TPS |
| `radius_packet_profile.py` | Packet builder from PCAP profile (dual-stack IPv6, APNs, MCC-MNC) |
| `pcap_profile.json` | Extracted profile from `atp-42_23062022.pcap` |
| `extract_pcap_profile.py` | Utility to regenerate profile from PCAP |
| Removed clutter | `custom_report.txt`, `radius-client.txt`, `generate_dummy_packets.py`, binary PCAP dumps |

Traffic is **Accounting-Request only** (Start / Stop / Interim-Update) — no Access-Request / auth path in the load profile.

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

1. TRex (or live NAS) sends Accounting-Request to APISIX `:1813`.
2. `radius-proxy` proxies to enterprise backends (OLA Electric, Ather Motors) **and** runs `rlm_kafka` in the accounting section.
3. `rlm_kafka` emits JSON to `radius-accounting-events`:

   - **start** — session opened, subscriber, NAS IPv6, framed IP
   - **interim** — periodic usage snapshot
   - **stop** — final octets and session time (billing anchor)

4. Consumers (not in this repo) subscribe without touching FreeRADIUS config again.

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
| APISIX | `devopsartifact.jio.com/docker-virtual-all/apache/apisix` | `3.11.0-debian` |
| Kafka | `devopsartifact.jio.com/docker-virtual-all/bitnami/kafka` | `3.7.0` |
| Grafana | `devopsartifact.jio.com/docker-virtual-all/grafana/grafana` | `10.0.3` |

---

## Quick deploy reference

```bash
# Build image (amd64)
./scripts/build-freeradius-kafka.sh
docker push docker.io/sandy007x/freeradius-kafka:3.2.4-kafka

# Deploy (namespace from values.yaml)
./scripts/deploy.sh
# or: NAMESPACE=freeradius ./scripts/deploy.sh

# Load test
python3 trex/trex_radius_runner.py --profile-file trex/pcap_profile.json --pps 500
```

---

## Files added / removed (summary)

**Added:** `freeradius/`, `scripts/build-freeradius-kafka.sh`, `scripts/deploy.sh`, `trex/pcap_profile.json`, `trex/radius_packet_profile.py`, `trex/extract_pcap_profile.py`, Kafka/Grafana/APISIX templates, dashboard JSONs, Lua metric plugins.

**Removed:** Redis artifacts, dummy FreeRADIUS trees, stunnel samples, large TRex report/capture clutter, redundant README/architecture markdown.

**Net:** ~6,800 lines added, ~16,400 lines removed (mostly deleted generated reports and docs).