# Minikube — `radius-minikube` umbrella chart

Helm umbrella wrapping `helm/radius-apisix` (v0.7.0+) with minikube-specific overrides and **load generator enabled**.

New: Postgres data warehouse, `cdr` processor, enterprise `sinks` (log | http/https | radius), `freeradius.egress.radiusDestinations` for direct RADIUS fanout from aaa-server. The aaa-server contains only the main FreeRADIUS container.

## Layout

```
minikube-helm-charts/
  Chart.yaml          # depends on ../helm/radius-apisix
  values.yaml         # radius-apisix.* overrides (IPv4, local images, loadGenerator)
  deploy.sh           # undeploy + build images + helm install
  undeploy.sh         # helm uninstall
  run-radius-load.sh  # kubectl exec → radclient burst
  build-images.sh     # sandy007x/freeradius-kafka + sandy007x/radius-load → minikube

load-generator/       # Docker image source (radclient + atp-42 txt)
  Dockerfile
  run-load.sh
  atp-42_23062022.radclient.txt
  pcap-to-radclient.py
```

## Deploy

```bash
./minikube-helm-charts/deploy.sh
kubectl get deploy -n freeradius
```

| Deployment | Image | Role |
|------------|-------|------|
| `aaa-server` | `sandy007x/freeradius-kafka` | Heart — RADIUS + Kafka publish (+ optional RADIUS fanout) |
| `kafka-broker` | `bitnamilegacy/kafka` | Event bus (decouples producer/consumers) |
| `apisix-radius-lb` | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11` | UDP :1813 LB |
| `radius-load` | `sandy007x/radius-load` | radclient (sleep ∞; exec load on demand) |
| `*-consumer` | `bitnamilegacy/kafka` | Per-APN: Kafka consumer + sinks |

## Load test

```bash
./minikube-helm-charts/run-radius-load.sh
PPS=20 REPEAT=10 ./minikube-helm-charts/run-radius-load.sh
```

## Prod images

| Component | Docker Hub | Prod (Jio virtual-all) |
|-----------|------------|-------------------------|
| aaa-server | `docker.io/sandy007x/freeradius-kafka` | `devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka` |
| radius-load | `docker.io/sandy007x/radius-load` | `devopsartifact.jio.com/docker-virtual-all/sandy007x/radius-load` |

Build & push (core images):

```bash
./scripts/build-freeradius-kafka.sh
./scripts/build-radius-load.sh
docker push docker.io/sandy007x/radius-load:1.0.0
```

## Why Kafka?

`aaa-server` publishes once to a **topic** for async eventing (CDRs, logging, multi-consumer fan-out). Delivery to enterprises is handled by dedicated Kafka consumers + configurable sinks.

The aaa-server deployment contains only the main FreeRADIUS container.

## Current Data Flow (Kafka primary)

1. Source sends **UDP** Accounting-Request to `apisix-radius-lb:1813`.
2. APISIX forwards to `aaa-server:1813`.
3. FreeRADIUS receives, masks PII, publishes to Kafka topic, returns ACK.
4. Kafka consumers per enterprise filter and send to configured sinks (log/http/radius).
5. (Optional) Direct RADIUS fanout from aaa-server if `egress.radiusDestinations` configured.

The `aaa-server` Deployment has only the main FreeRADIUS container.

## Enterprise log masking

PII masking (User-Name, Calling-Station-Id, NAS/Framed IPs) is implemented at **aaa-server** FreeRADIUS level (`update request` attributes before kafka + detail). Masked data appears in aaa-server logs, the Kafka topic, and all enterprise consumers/sinks. APN remains clear for routing. See masking-account-info.md.

## Observability & Latency (Prometheus)

For local testing of proxy-introduced latency on TRex accounting traffic you can enable Prometheus + Grafana together:

```bash
# via command line or edit minikube-helm-charts/values.yaml
--set radius-apisix.prometheus.enabled=true \
--set radius-apisix.grafana.enabled=true \
--set radius-apisix.grafana.bearerTokenAuth=false
```

- Self-hosted Prometheus scrapes `/radius/metrics` and `/apisix/prometheus/metrics`.
- Access logs include `session_time` and `upstream_connect_time`.
- Grafana datasource automatically points at the local Prometheus.

See the dedicated guide: `docs/observability-prometheus-and-latency.md` (contains the exact reference patterns taken from `iperf-reference/.../apisix/templates`).

Delivery to partners uses Kafka consumers + sinks.

```bash
# Verify split after load test
kubectl logs -n freeradius deploy/aaa-server --tail=10 | grep User-Name      # cleartext
kubectl logs -n freeradius deploy/ola-electric-data --tail=10 | grep User-Name  # xxxxx
```

Details: [masking-account-info.md](../masking-account-info.md)

## Chart updates

After changing `helm/radius-apisix/`, repackage the subchart:

```bash
helm dependency update minikube-helm-charts
helm upgrade radius minikube-helm-charts -n freeradius -f minikube-helm-charts/values.yaml
```

## Related docs

| Doc | Purpose |
|-----|---------|
| [deployment-guide.md](../deployment-guide.md) | Full minikube + prod deploy |
| [architecture.md](../architecture.md) | Data flow and component roles |
| [masking-account-info.md](../masking-account-info.md) | Enterprise PII masking |

## Teardown

```bash
./minikube-helm-charts/undeploy.sh
```