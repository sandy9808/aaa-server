# AAA Proxy — Live Demo Runbook

> Run these commands **step-by-step** while real traffic is flowing from PGW/TRex to demonstrate each requirement.  
> Replace `NS` with your namespace (e.g. `freeradius-kafka`).

```bash
NS=freeradius-kafka
```

---

## 0. Pre-check: What's Running

```bash
oc get pods -n $NS -o wide
```

Expected pods:
| Pod | Role |
|-----|------|
| `apisix-radius-lb-*` | RADIUS L4 load balancer + metrics |
| `aaa-server-*` | FreeRADIUS proxy + Kafka producer |
| `kafka-broker-*` | Kafka cluster |
| `ola-electric-data-consumer-*` | Per-APN enterprise consumer |
| `ather-motors-data-consumer-*` | Per-APN enterprise consumer |
| `jiociot2-data-consumer-*` | Per-APN enterprise consumer |
| `warehouse-writer-*` | Postgres DW ingester |
| `postgres-*` | PostgreSQL data warehouse |
| `cdr-processor-*` | CDR correlator |
| `grafana-*` | Dashboards |

---

## 1. Session-Based Accounting (Start, Interim, Stop)

> **Requirement**: Collect and process subscriber accounting records from PGW — session lifecycle.

### 1a. Watch Live Kafka Events (raw from aaa-server)

```bash
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 20
```

**What to show**: Each JSON line has `"status":"start"`, `"status":"interim"`, or `"status":"stop"` — proving all three session lifecycle phases are captured.

### 1b. Filter by Status Type

```bash
# Show only START events
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 100 2>/dev/null | grep '"status":"start"' | head -5

# Show only STOP events
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 100 2>/dev/null | grep '"status":"stop"' | head -5

# Show only INTERIM-UPDATE events
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 100 2>/dev/null | grep '"status":"interim"' | head -5
```

### 1c. Watch aaa-server Live JSON Logs

```bash
oc logs pod/aaa-server-5878f5c697-6t9ps --tail=50
```

**What to show**: Every Accounting-Request is logged as a single JSON line with all 3GPP attributes.

---

## 2. Event-Based Accounting (Volume, Time, QoS Changes)

> **Requirement**: Event-based accounting via Interim-Update messages with counters.

### 2a. Show Volume/Time Counters in Interim Updates

```bash
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 200 2>/dev/null \
  | grep '"status":"interim"' | head -3
```

**What to show in the output**:
- `"input_octets"` / `"output_octets"` → **volume-based** trigger
- `"session_time"` → **time-based** trigger
- `"input_packets"` / `"output_packets"` → packet counters
- Increasing values across successive interim-updates for the same `session_id` prove event-triggered reporting

### 2b. Track a Single Session's Event Progression

```bash
# Pick a session_id from any event, then trace its lifecycle:
SESSION_ID=$(oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 50 2>/dev/null \
  | grep '"status":"start"' | head -1 | sed -n 's/.*"session_id":"\([^"]*\)".*/\1/p')

echo "Tracking session: $SESSION_ID"

oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 500 2>/dev/null \
  | grep "$SESSION_ID"
```

**What to show**: Start → Interim(s) with growing counters → Stop. This proves the full session lifecycle with event-based volume/time triggers.

---

## 3. Interim Update Intervals (Operator-Defined)

> **Requirement**: Support for interim updates as per operator-defined intervals.

### 3a. Show `interim_interval` Field in Events

```bash
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --max-messages 50 2>/dev/null \
  | grep '"interim_interval"' | head -5 | python3 -c "
import sys, json
for line in sys.stdin:
    try:
        d = json.loads(line.strip())
        print(f'  Session: {d.get(\"session_id\",\"?\")[:16]}  Status: {d[\"status\"]:8s}  Interval: {d.get(\"interim_interval\",0)}s  Volume: {d.get(\"input_octets\",0)}+{d.get(\"output_octets\",0)} bytes')
    except: pass
"
```

**What to show**: The `interim_interval` field (in seconds) reflects the PGW's configured `Acct-Interim-Interval`. The proxy faithfully forwards whatever interval the PGW operator configured.

---

## 4. Per-Enterprise / Multi-Customer Delivery

> **Requirement**: Distribution to multiple endpoints — per-APN enterprise filtering.

### 4a. Watch Enterprise Consumer Logs

```bash
# OLA Electric consumer
oc logs deploy/ola-electric-data-consumer -n $NS --tail=10 -f

# Ather Motors consumer
oc logs deploy/ather-motors-data-consumer -n $NS --tail=10 -f

# JIOCIOT2 consumer
oc logs deploy/jiociot2-data-consumer -n $NS --tail=10 -f
```

**What to show**: Each consumer only sees events matching its APN — proving per-customer isolation and multi-destination delivery.

---

## 5. PostgreSQL Data Warehouse

> **Requirement**: Long-term storage and analytics of accounting records.

> [!IMPORTANT]
> Requires `postgres.enabled: true` in values.yaml. If not enabled yet:
> ```bash
> helm upgrade freeradius . -n $NS --set postgres.enabled=true --reuse-values
> ```

### 5a. Check Warehouse Writer is Ingesting

```bash
oc logs deploy/warehouse-writer -n $NS --tail=20
```

### 5b. Query Raw Accounting Events

```bash
oc exec -it deploy/postgres -n $NS -- \
  psql -U radiusdw -d radius_accounting -c \
  "SELECT apn, status, session_id, input_octets, output_octets, session_time, created_at 
   FROM accounting_events 
   ORDER BY created_at DESC 
   LIMIT 15;"
```

### 5c. Count Events by Status (Session-Based Proof)

```bash
oc exec -it deploy/postgres -n $NS -- \
  psql -U radiusdw -d radius_accounting -c \
  "SELECT status, COUNT(*) as count 
   FROM accounting_events 
   GROUP BY status 
   ORDER BY count DESC;"
```

**What to show**: Rows for `start`, `interim`, `stop` — proving all session phases are stored.

### 5d. Count Events by Enterprise/APN

```bash
oc exec -it deploy/postgres -n $NS -- \
  psql -U radiusdw -d radius_accounting -c \
  "SELECT apn, status, COUNT(*) 
   FROM accounting_events 
   GROUP BY apn, status 
   ORDER BY apn, status;"
```

### 5e. Show Data Volume Growth

```bash
oc exec -it deploy/postgres -n $NS -- \
  psql -U radiusdw -d radius_accounting -c \
  "SELECT pg_size_pretty(pg_total_relation_size('accounting_events')) as table_size,
          (SELECT COUNT(*) FROM accounting_events) as total_rows;"
```

### 5f. Show Correlated Sessions (if enabled)

```bash
oc exec -it deploy/postgres -n $NS -- \
  psql -U radiusdw -d radius_accounting -c \
  "SELECT session_id, apn, 
          start_time, stop_time, 
          total_input_octets, total_output_octets, 
          total_session_time, interim_count
   FROM correlated_sessions 
   ORDER BY start_time DESC 
   LIMIT 10;"
```

---

## 6. CDR Generation

> **Requirement**: CDR generation — correlated CDRs written to local storage.

> [!IMPORTANT]
> Requires `cdr.enabled: true` in values.yaml. If not enabled yet:
> ```bash
> helm upgrade freeradius . -n $NS --set cdr.enabled=true --reuse-values
> ```

### 6a. List Generated CDR Files

```bash
oc exec -it deploy/cdr-processor -n $NS -- ls -lah /cdrs/
```

### 6b. View a CDR File Content

```bash
oc exec -it deploy/cdr-processor -n $NS -- \
  sh -c 'cat /cdrs/$(ls -t /cdrs/ | head -1)' | python3 -m json.tool
```

### 6c. Count CDRs Generated

```bash
oc exec -it deploy/cdr-processor -n $NS -- \
  sh -c 'echo "CDR files: $(ls /cdrs/ | wc -l)  |  Total size: $(du -sh /cdrs/ | cut -f1)"'
```

### 6d. Watch CDR Correlator Live

```bash
oc logs deploy/cdr-processor -n $NS --tail=20 -f
```

**What to show**: CDR files are JSON with correlated Start+Interim(s)+Stop merged into one record per session.

---

## 7. APISIX Metrics, Prometheus & Grafana (Latency)

### 7a. Check Latency Metrics

The APISIX pod exposes both:

- Custom introduced latency metrics (computed in our Lua plugins)
- Native APISIX stream metrics (`apisix_stream_*`)

```bash
# Custom (including introduced latency)
kubectl port-forward -n $NS svc/apisix-radius-lb 9080:9080
curl -s http://localhost:9080/radius/metrics | grep -E 'introduced|session_time'

# Native APISIX stream latency
kubectl port-forward -n $NS svc/apisix-radius-lb 9091:9091
curl -s http://localhost:9091/apisix/prometheus/metrics | grep -E 'apisix_stream_(session_duration|upstream_latency)'
```

See the full guide: `docs/observability-prometheus-and-latency.md`.

**Note on logs:** Access logs are emitted from the `log` phase and should contain complete values for upstream, status, upstream_connect and upstream_first_byte. (We no longer emit from preread to avoid incomplete data.)

### 7b. Check Kafka Topic Stats

```bash
oc exec -it kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server localhost:9092 --describe --all-groups
```

---

## Quick One-Liner Summary Demo

Run this single command to show the entire pipeline in action:

```bash
echo "=== PIPELINE STATUS ===" && \
echo "" && \
echo "--- Kafka Topic Messages ---" && \
oc exec kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-run-class.sh kafka.tools.GetOffsetShell \
  --broker-list localhost:9092 --topic radius-accounting-events 2>/dev/null && \
echo "" && \
echo "--- Event Counts by Status ---" && \
oc exec kafka-broker-7bbd9fd668-b5zwg -n $NS -- \
  /opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic radius-accounting-events \
  --from-beginning --timeout-ms 5000 2>/dev/null \
  | grep -c '"status":"start"' | xargs -I{} echo "  Start events: {}" && \
echo "" && \
echo "--- Pods Running ---" && \
oc get pods -n $NS --no-headers | awk '{print "  "$1" "$3}'
```

---

> [!TIP]
> **Demo Flow**: Start with Section 0 (pods overview) → Section 1 (session-based) → Section 2 (event-based counters) → Section 3 (interim intervals) → Section 4 (multi-enterprise) → Section 5 (postgres) → Section 6 (CDRs) → Section 7 (Grafana dashboard)
