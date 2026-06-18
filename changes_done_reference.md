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
| `091ab75` | Add `namespace` key in values, this reference doc |
| `52fb249` | Kafka-mode `radius-proxy` and per-APN enterprise consumer deployments |
| `5cce06b` | Fix `ModuleNotFoundError: radius_packet_profile` on TRex host; add `install-trex-load.sh` |
| `a3dea29` | Consolidate TRex load test into single self-contained `radload.py` |
| `013fefb` | Remove obsolete `trex/` utilities (`extract_pcap_profile.py`, `pcap_profile.json`, `pcap_replay.sh`) |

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
| `radload.py` | **Single self-contained script** — packet builder + TRex STL runner + built-in PCAP profile (no extra modules or JSON files) |
| `trex_cfg.yaml` | TRex server NIC config for indrahost (Mellanox `a2:00.0` / `a2:00.1`) |
| `scripts/install-trex-load.sh` | Copies only `radload.py` to `/opt/trex/v3.06/` on the TRex host |
| **Removed** | `trex_radius_runner.py`, `radius_packet_profile.py`, `pcap_profile.json`, `extract_pcap_profile.py`, `pcap_replay.sh` (merged into or superseded by `radload.py`) |
| **Bug fix** | Resolved `ModuleNotFoundError: No module named 'radius_packet_profile'` when running `python3 radload.py` on indrahost — caused by copying only the runner script without its dependency modules |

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

# Load test (on TRex host after install-trex-load.sh)
python3 /opt/trex/v3.06/radload.py --pps 500 --duration 300
```

---

## Files added / removed (summary)

**Added:** `freeradius/`, `scripts/build-freeradius-kafka.sh`, `scripts/deploy.sh`, `scripts/install-trex-load.sh`, `trex/radload.py`, `trex/trex_cfg.yaml`, Kafka/Grafana/APISIX templates, dashboard JSONs, Lua metric plugins, this reference doc.

**Removed:** Redis artifacts, dummy FreeRADIUS trees, stunnel samples, split TRex scripts (`trex_radius_runner.py`, `radius_packet_profile.py`, `pcap_profile.json`, `extract_pcap_profile.py`, `pcap_replay.sh`), large TRex report/capture clutter, redundant README/architecture markdown.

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
| `bitnami/kafka:3.7.0` | **Consumer** (cold path) | `kafka-console-consumer.sh` **reads** from Kafka topic |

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
| APISIX | `apache/apisix:3.11.0-debian` | UDP :1813 stream LB to `radius-proxy` |
| radius-proxy | `sandy007x/freeradius-kafka:3.2.4-kafka` | RADIUS proxy + Kafka producer |
| Kafka broker | `bitnami/kafka:3.7.0` | In-cluster event bus |
| Enterprise consumers | `bitnami/kafka:3.7.0` | Per-APN Kafka readers (demo shell filter) |
| Grafana | `grafana/grafana:10.0.3` | 5 operational dashboards |

Cluster pull path: `devopsartifact.jio.com/docker-virtual-all/...`

---

### Q8. What is the end-to-end traffic path during a load test?

```
indrahost TRex (radload.py)
  → APISIX LoadBalancer/NodePort (:1813 UDP, IPv6)
    → radius-proxy pods (FreeRADIUS + rlm_kafka)
      → Kafka topic: radius-accounting-events
        → ola-electric-data / ather-motors-data / jiociot2-data (filter by APN → logs)
      → Accounting-Response UDP ACK back toward source
```

Grafana dashboards: `radius-aaa-operations`, `kafka-accounting`, `apisix-scaling`, `trex-load-test`.

---

### Q9. What is production-ready vs placeholder today?

| Ready | Placeholder / next step |
|-------|-------------------------|
| RADIUS ingress via APISIX | Enterprise RadSec/stunnel path removed — confirm target connectivity |
| Async publish to Kafka via `rlm_kafka` | Consumer pods log to stdout — replace with real billing/API sinks |
| Per-APN consumer group isolation (demo) | Move to efficient routing (topic-per-APN or partition keys) |
| PCAP-realistic TRex traffic (`radload.py`) | Interim-Update stream not in current 6-stream profile (Start/Stop only) |
| Grafana observability | Alerting rules / on-call runbooks not in repo |
| Helm one-command deploy (`scripts/deploy.sh`) | CI/CD pipeline and prod values/secrets not defined here |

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