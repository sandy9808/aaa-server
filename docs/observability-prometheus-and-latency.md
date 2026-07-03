# Observability: Prometheus + Latency Monitoring for APISIX Ingress

> **Building the Latency Feature** — This doc explains both *what* we measure and *how* it is implemented in the custom plugins + configuration.

This document describes how we capture and expose **latency introduced by the APISIX proxy** for RADIUS Accounting records (generated via TRex/radload).

## Background & Goal

- Traffic is UDP (RADIUS Accounting on port 1813).
- We want per-record visibility into:
  - Total time spent in APISIX (`$session_time`)
  - Time spent waiting on the upstream (FreeRADIUS)
  - **Latency introduced by APISIX itself** (plugin execution, routing, overhead)

Formula used:
```
Introduced Latency ≈ $session_time - $upstream_first_byte_time
```

**Note:** The "introduced latency" we compute is the *proxy overhead* added by APISIX (plugins, routing, etc.). For true end-to-end application latency (from RADIUS client to server response), see "3. If you need latency" below.

See the reference guide: "Understanding and Managing Latency in APISIX".

## Implementation: How the Latency Feature is Built

We combine three things:

1. **Built-in APISIX `prometheus` plugin** (enabled for stream) → gives native `apisix_stream_session_duration` and `apisix_stream_upstream_latency`.
2. **Custom stream plugins** (see below) → compute and expose "introduced latency".
3. **Enhanced access logging** → per-packet visibility with all timing variables.

**Note on plugin name**: We use the standard `prometheus` plugin under `stream_plugins` (not `stream-prometheus`). The custom image we use does not bundle a separate `stream-prometheus` module, but the generic `prometheus` plugin still exports the required stream latency metrics when attached to UDP stream routes.

### Key Files & Plugins

#### 1. `radius-stream-access-log.lua`
Emits detailed per-record access logs in the `log` phase (full upstream, status, timing vars are available). Preread no longer emits access log lines.

```lua
local introduced = math.max(0, session_time - upstream_first)
-- Logs:
"RADIUS stream access | phase=preread|log | ... | session_time=... | upstream_first_byte=... | introduced_latency=... | ..."
```

**Note:** Detailed per-request access logs are now emitted only from the `log` phase (where upstream timing variables like $upstream_first_byte_time, $upstream_connect_time and $status are populated). The preread hook no longer emits access lines to avoid showing incomplete upstream/status values.

#### 2. `radius-traffic-metrics.lua` (the collector)
In the `log` phase we read the nginx variables and record them:

```lua
local session_time = tonumber(ngx.var.session_time) or 0
local upstream_first = tonumber(ngx.var.upstream_first_byte_time) or 0
local introduced = math.max(0, session_time - upstream_first)

-- Stored in lua_shared_dict radius_metrics
dict:incr("introduced_sum", introduced, 0)
dict:incr("introduced_count", 1, 0)
dict:set("last_introduced_latency", introduced)
```

Then `write_metrics_file()` serializes avg + last values.

#### 3. `radius-metrics-endpoint.lua`
Exposes the data at `/radius/metrics` (in Prometheus text format):

```text
radius_avg_introduced_latency_seconds ...
radius_last_introduced_latency_seconds ...
radius_avg_session_time_seconds ...
radius_last_session_time_seconds ...
```

### Native APISIX Stream Metrics
Because we enable the `prometheus` plugin for stream routes, Prometheus also gets:

- `apisix_stream_session_duration`
- `apisix_stream_upstream_latency`

These are available on the standard `/apisix/prometheus/metrics` endpoint (port 9091).

## 2. What metrics are available for stream traffic?

If stream Prometheus metrics are enabled, you'll typically see metrics such as:

- active stream connections (TCP)
- bytes in/out
- total sessions

UDP is connectionless, so there isn't a "request duration" metric comparable to HTTP.

## 3. If you need latency, you have a few options

### Option A (Recommended): Measure at the application (Server-Side App Latency)

If your RADIUS accounting server sends a response (Accounting-Response), instrument the server to record:

**app_latency = response_timestamp - request_timestamp**

This gives the **true end-to-end application latency** (time spent inside FreeRADIUS processing the accounting record), independent of the proxy.

#### How It Is Implemented (Current Code)

1. **In FreeRADIUS site configuration** (`helm/radius-apisix/templates/kafka/aaa-server-config.yaml`):
   - Early in the `accounting {}` section (right after masking), we capture the server receive time:
     ```unlang
     update request {
         Tmp-Integer-0 := "%{date:%s}"
     }
     ```
   - The `date` module is loaded reliably:
     - Config file mounted at both `mods-available/date` and `mods-enabled/date`
     - Explicit inline definition inside the `modules {}` block in `radiusd.conf`
     - `instantiate { date }` to ensure the xlat is available

2. **In rlm_kafka messages** (`helm/radius-apisix/templates/kafka/kafka-config.yaml` → `messages.conf`):
   - At message emission time (when the Kafka module runs), we record the current time and compute the delta:
     ```json
     "server_time": "%{date:%s}",
     "app_latency": "%{expr: %{date:%s} - %{Tmp-Integer-0} }"
     ```

3. **Result**: Every Start/Interim/Stop JSON published to the `radius-accounting-events` Kafka topic now contains the two fields.

#### Where to See the Server-Side Latency

- **In the raw Kafka payload** (most direct):
  - The fields `server_time` and `app_latency` (in seconds, with sub-second precision possible via expr) are inside the JSON messages sent by the `kafka` module.

- **Consumer logs** (the per-enterprise consumers):
  ```bash
  kubectl logs -l apn=OLA.Electric -n <namespace> --tail=50 | grep -E 'server_time|app_latency'
  # same for ather-motors, jiociot2 etc.
  ```

- **Warehouse writer logs** (ingests into Postgres):
  ```bash
  kubectl logs deploy/warehouse-writer -n <namespace> --tail=30
  ```

- **Postgres (recommended for analysis)**:
  ```sql
  -- Via warehouse-writer pod or psql
  SELECT 
      session_id,
      status,
      server_time,
      app_latency,
      event_timestamp,
      raw_json->>'server_time' as raw_server_time,
      raw_json->>'app_latency' as raw_app_latency
  FROM accounting_events
  ORDER BY received_at DESC
  LIMIT 20;
  ```
  Note: Extra fields live in `raw_json` (JSONB) + may be promoted to top-level columns later.

- **Demo UI / API**:
  - The demo events endpoint (`/api/events`) and UI events tab surface rows from Postgres.
  - Look for the `server_time` / `app_latency` columns in the table or raw event JSON.

- **aaa-server pod logs** (with verbose mode):
  ```bash
  # Enable full logs
  --set freeradius.detailedLog.enabled=true
  kubectl logs deploy/aaa-server -n <namespace> | grep -E 'Tmp-Integer|date:%s|accounting'
  ```

- **Grafana**:
  - Currently focused on APISIX proxy latency.
  - You can add custom panels querying `raw_json` or dedicated columns from the Postgres datasource.

#### How to Enable

It is enabled by default when using the `freeradius.stack` + `kafka` path (the normal aaa-server deployment).

To force verbose output while debugging latency:
```bash
helm upgrade --install ... \
  --set freeradius.detailedLog.enabled=true
```

#### Important Notes

- `app_latency` measures time **inside** the FreeRADIUS server between receiving the packet and emitting the Kafka message (very close to response time).
- This is complementary to (and usually larger than) the APISIX "introduced" latency.
- Requires the `date` module (we ship both file + inline definition to avoid parse errors like `Failed parsing expanded string: %{date:%s}`).
- Works for Start, Interim-Update, and Stop records.

#### Troubleshooting the Date Module

If you see:
```
Failed parsing expanded string: %{date:%s}
        ^ Invalid variable expansion
```

We fixed it by:
- Mounting `date { format = "%s" }` to both `mods-available/` and `mods-enabled/`
- Adding an explicit `date { ... }` block inside the `modules {}` section of our custom `radiusd.conf`
- Keeping `instantiate { date }`

After changes, always do a full `helm upgrade` (the checksum annotation on the Deployment will trigger a rollout).

This Option A approach gives you the real "3rd point" latency the team was looking for (client → proxy → server processing).

### Important Config

**Stream timeouts** (affects session duration measurement):

```yaml
stream:
  proxy_responses: 1
  udp_timeout: 5s
```

**Access log format** (enriched with timing fields):

```yaml
access_log_format: |
  ... | SessionTime: $session_time | ... | UpstreamFirstByte: $upstream_first_byte_time | ...
```

See `apisix-configmap.yaml` for the full current format.

## Building the Latency Feature (Key Files)

To add or modify this feature, you typically touch these files:

| File | What you usually change |
|------|-------------------------|
| `helm/radius-apisix/templates/apisix/apisix-configmap.yaml` | `stream_plugins`, `udp_timeout`, `access_log_format` |
| `helm/radius-apisix/templates/apisix/apisix-route.yaml` | Attach `prometheus: {}` + custom radius plugins to the 1813 stream route |
| `helm/radius-apisix/files/apisix-plugins/radius-traffic-metrics.lua` | Add more latency fields into the shared dict |
| `helm/radius-apisix/files/apisix-plugins/radius-stream-access-log.lua` | Improve log format / add more timing variables |
| `helm/radius-apisix/files/apisix-plugins/radius-metrics-endpoint.lua` | Expose new fields from the JSON as Prometheus metrics |
| `helm/radius-apisix/values.yaml` | `apisix.udpTimeout`, `apisix.prometheus.*` |
| `files/dashboards/operations.json` | Add latency panels |

### Enabling the Feature

Make sure this is set (it is by default):

```yaml
apisix:
  prometheus:
    enabled: true
  udpTimeout: 5s
```

### Adding a New Latency Field

Typical flow:

1. Read the nginx variable in `radius-traffic-metrics.lua` (in the `log` phase).
2. Store it in the shared dict.
3. Pass it through `write_metrics_file()`.
4. Read it in `radius-metrics-endpoint.lua` and add a `# HELP` line.

Example (introduced latency already implemented this way).

## Verifying

```bash
# 1. Check logs (look for `phase=log` lines)
kubectl logs -n freeradius deploy/apisix-radius-lb -c apisix | grep -E 'phase=log.*introduced'

# preread lines show incomplete introduced_latency (== session_time)

# 2. Check custom metrics (recommended)
kubectl port-forward -n freeradius svc/apisix-radius-lb 9080:9080
curl -s http://localhost:9080/radius/metrics | grep -E 'introduced|session_time'

# 3. Check native APISIX stream metrics
kubectl port-forward -n freeradius svc/apisix-radius-lb 9091:9091
curl -s http://localhost:9091/apisix/prometheus/metrics | grep apisix_stream
```

## Viewing in Grafana

The Prometheus datasource points at APISIX by default (`:9091`).

Useful queries:
- `radius_last_introduced_latency_seconds`
- `rate(apisix_stream_session_duration_bucket[5m])`
- `histogram_quantile(0.95, sum(rate(apisix_stream_upstream_latency_bucket[5m])) by (le))`

The Operations dashboard already contains basic panels for the custom introduced latency metrics.

## Files Involved in Building the Latency Feature

| Purpose                        | File |
|--------------------------------|------|
| Stream config + timeouts + log format | `helm/.../apisix-configmap.yaml` |
| Attach plugins to the UDP route     | `helm/.../apisix-route.yaml` |
| Capture + compute introduced latency| `files/apisix-plugins/radius-traffic-metrics.lua` |
| Per-record logging with timing      | `files/apisix-plugins/radius-stream-access-log.lua` |
| Expose latency as Prometheus metrics| `files/apisix-plugins/radius-metrics-endpoint.lua` |
| Dashboard panels                    | `files/dashboards/operations.json` |

## Future Enhancements

- Add proper histogram buckets for `introduced_latency`.
- Per `Acct-Status-Type` breakdown (Start / Interim / Stop).
- Alerts on p95 introduced latency.

This gives you clear, actionable visibility into how much latency the APISIX layer is adding at scale.
