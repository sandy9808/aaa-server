# Observability: Prometheus + Latency Monitoring for APISIX Ingress

This document describes the Prometheus integration added to support detailed visibility into **latency introduced by the proxy platform** (APISIX) for RADIUS Accounting records generated via TRex / radload.

## Background

- TRex (or UDP-direct radload) generates realistic RADIUS Accounting-Request traffic (Start / Interim-Update / Stop).
- All ingress hits `apisix-radius-lb:1813` (UDP stream proxy).
- APISIX load-balances to `aaa-server` (FreeRADIUS + rlm_kafka).
- The hot path must stay low-latency: client receives ACK quickly.
- The feature adds the ability to measure and break down **latency introduced by APISIX** itself (following the Apache APISIX latency model: downstream, NGINX, Lua plugin, upstream interaction).

See the reference guide: "Understanding and Managing Latency in APISIX".

## Implementation Reference

The configuration follows patterns used in the iperf reference charts:

- `iperf-reference/iperf/helm-jioblaze/jioblaze-2/charts/apisix/templates/cm-apisix-config-*.yaml`
- `.../cm-apisix-route.yaml`

Key elements copied/adapted:
- Enable the built-in `prometheus` stream plugin.
- Configure `plugin_attr.prometheus.export_addr` + port (default 9091).
- Attach `prometheus: {}` to the relevant stream route.
- Export on a dedicated listener (`/apisix/prometheus/metrics`).

In addition to the built-in exporter we keep our custom:
- `/radius/metrics` (radius-traffic-metrics + radius-metrics-endpoint Lua plugins) for PPS, scaling decisions, and total packets.
- Enhanced stream access logging with `$session_time` and `$upstream_connect_time`.

## Enabled Components

### 1. APISIX Prometheus Plugin (built-in)

When `apisix.prometheus.enabled: true` (default):

```yaml
stream_plugins:
  - prometheus
  # + our radius-* plugins

plugin_attr:
  prometheus:
    export_addr:
      ip: "0.0.0.0"   # or "[::]" for IPv6
      port: 9091
    export_uri: /apisix/prometheus/metrics
```

The plugin is also attached to the 1813 stream_route:

```yaml
stream_routes:
  - id: 1
    server_port: 1813
    plugins:
      ...
      prometheus: {}
```

This gives standard APISIX metrics including latency series:
- `apisix_http_latency_*` / upstream / request buckets (when applicable)
- Stream connection + traffic metrics
- Per-route stats

### 2. Custom RADIUS Metrics (always available when grafana/scaling enabled)

Exposed on port 9080 (configurable via `apisix.metricsPort`):
- `radius_packets_per_second`
- `radius_packets_total`
- `radius_desired_replicas`

### 3. Enhanced Access Logs

Nginx stream access log + Lua plugin now include timing:

```
[$time_local] | Client IP: ... | Upstream IP: ... | ... | Session Time: X sec | Upstream Connect: Y sec
```

Plus detailed Lua line:
```
RADIUS stream access | client=... | upstream=... | ... | session_time=... | upstream_connect=... | ...
```

These directly surface time spent inside the proxy vs time talking to the upstream aaa-server.

### 4. Prometheus Scraping

**Default (recommended for latency):**
- Grafana is provisioned to point directly at `http://apisix-radius-lb.<ns>.svc.cluster.local:9091`
- This gives direct access to the latency metrics (`/apisix/prometheus/metrics`) from the plugin running inside APISIX.
- This is the cleanest way to track "latency introduced by the proxy platform" for TRex accounting records.
- `PodMonitor` allows OpenShift monitoring to scrape the endpoints when desired.

**Self-hosted Prometheus (own deployment):**
- Set `prometheus.enabled: true`.
- Deploys a separate `prometheus` Deployment + Service.
- Grafana datasource switches to the internal self-hosted URL.
- Useful if you want a dedicated scraper + longer retention inside the namespace.

## Configuration

### values.yaml (excerpt)

```yaml
apisix:
  prometheus:
    enabled: true
    exportPort: 9091

prometheus:          # self-hosted Prometheus server (optional)
  enabled: false
  image:
    repository: devopsartifact.jio.com/docker-virtual-all/prometheus/prometheus
    tag: "v2.47.0"
  port: 9090
  retention: 24h

grafana:
  # Provisioning automatically uses APISIX on port 9091 for latency metrics.
  # Set prometheusUrl only if you want to override to an external Prometheus.
  bearerTokenAuth: false
  tlsSkipVerify: false
```

### Minikube example (self-contained)

```bash
# In minikube-helm-charts/values.yaml or on command line
--set radius-apisix.prometheus.enabled=true \
--set radius-apisix.grafana.enabled=true \
--set radius-apisix.grafana.bearerTokenAuth=false
```

Then port-forward Grafana and Prometheus as usual.

## Verifying the Feature

```bash
# Standard APISIX metrics (latency etc.)
kubectl port-forward -n freeradius svc/apisix-radius-lb 9091:9091
curl http://localhost:9091/apisix/prometheus/metrics | grep -E 'latency|upstream|apisix_'

# Custom metrics
curl http://localhost:9080/radius/metrics

# Logs (with timing)
kubectl logs -n freeradius deploy/apisix-radius-lb -c apisix | grep "RADIUS stream access"
```

## Using in Grafana

- Prometheus datasource is auto-provisioned (name: `Prometheus`, uid: `prometheus`).
- When `prometheus.enabled=true` the URL points inside the namespace.
- The separate self-hosted Prometheus (when `prometheus.enabled=true`) points Grafana to the local scraper instead.

Add panels for:
- Histogram quantiles of `apisix_*_latency` buckets
- Rate of accounting packets
- `session_time` derived from logs or custom metrics
- Comparison of APISIX processing time vs upstream response time

## Latency Breakdown (per the APISIX guide)

| Component                | How we capture it                          | Metric / Log field          |
|--------------------------|--------------------------------------------|-----------------------------|
| Downstream network       | Observed at APISIX ingress                 | session_time (part)         |
| APISIX / NGINX internal  | Built-in prometheus plugin + access log    | apisix latency, session_time|
| Lua plugin execution     | Custom radius-* plugins                    | Contributes to session_time |
| Upstream interaction     | `$upstream_connect_time` + response wait   | upstream_connect_time       |
| Total observed at proxy  | `$session_time` in log phase               | session_time                |

**APISIX Latency ≈ Total Latency — Upstream Interaction Latency**

## Related Files

- `helm/radius-apisix/templates/apisix/apisix-configmap.yaml`
- `helm/radius-apisix/templates/apisix/apisix-route.yaml`
- `helm/radius-apisix/templates/monitoring/prometheus-config.yaml`
- `helm/radius-apisix/templates/monitoring/prometheus.yaml`
- `helm/radius-apisix/templates/monitoring/podmonitor.yaml`
- `helm/radius-apisix/templates/monitoring/grafana-provisioning.yaml`

## Future Enhancements

- Export per-APN / per-status-type latency histograms from the custom Lua plugins.
- Add Grafana dashboard panels for proxy-added latency (P50/P95/P99).
- Use TRex latency thread data in combination with APISIX metrics for end-to-end view.

This feature was added to give precise, production-grade visibility into the latency cost of the APISIX ingress layer for high-scale IoT RADIUS accounting use cases.
