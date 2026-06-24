# IoT AAA Proxy

RADIUS accounting proxy with support for secure RadSec (stunnel + socat) for outgoing connections to enterprise APNs, Kafka for event bus, and Phase 2 features for CDR and HTTPS/REST.

## Features

- Collect and process subscriber accounting records from PGW (session-based Start/Interim/Stop + event-based volume/time/QoS changes via Interim-Updates; operator-defined interim intervals)
- **Postgres Data Warehouse**: central store (`accounting_events` + correlated `sessions` tables). Continuous processing loop ingests from Kafka with batching for high volume.
- Support concurrent sessions with high TPS rates for IoT Customers (tuned thread pool, scalable replicas/partitions, batch DB inserts)
- Forwarding of accounting records to multiple external customers/destinations simultaneously, based on configurable selection parameters (per-enterprise selectors + APN routing via Kafka consumer groups + DW queries)
- Configurable, per-customer filtering for each record format to enable customized data delivery (per-enterprise filter.statuses, min counters, output.format + sinks; DW supports rich SQL filtering per APN/customer)
- 3GPP compliance for session and event based accounting (2.3, 2.4)
- CDR generation with correlation (2.7) — now also persisted in Postgres DW
- Multi endpoint distribution with RADIUS and HTTPS (2.8)
- mTLS with stunnel using self-signed certs via Secrets (separate for server and client)
- IPv6 support

## Data Flow

The current data flow for accounting records is as follows (UDP to TCP conversion via socat, mTLS via stunnel):

1. Source (e.g., PGW or load generator) sends **UDP** Accounting-Request to apisix-radius-lb:1813.

2. APISIX forwards the UDP packet to aaa-server:1813 (UDP).

3. FreeRADIUS in aaa-server container receives it, processes (including Kafka publish + PII masking in request), and proxies the accounting packet to local UDP port (e.g., 18130) using the stunnel-out realm.

4. socat sidecar in aaa-server converts UDP to TCP: `socat UDP4-LISTEN:18130,fork TCP4:127.0.0.1:18131`

5. stunnel sidecar in aaa-server (client mode) takes the TCP, wraps in TLS (mTLS using client certs from mounted `stunnel-client-certs` Secret at /stunnel/client-certs), connects to the enterprise APN service (e.g. ola-electric-data.<ns>.svc:1813).

6. stunnel in the enterprise APN pod (server mode) accepts the TLS connection (mTLS using server certs from `stunnel-server-certs` Secret, requireCert=yes), converts back to TCP, forwards to local.

7. socat in enterprise pod converts TCP back to UDP: `socat TCP4-LISTEN:18132,fork UDP4:127.0.0.1:1813`

8. FreeRADIUS (or sinks) in the enterprise pod receives the UDP on 1813 and processes it (logs, http/https/radius sinks, further forwarding).

Stunnel configs use global `foreground = yes` / output (from main branch reference). Internal uses 127.0.0.1 + IPv4 for loopback reliability; external uses IPv6 capable listeners.

Kafka path is parallel for event distribution / CDR.

See [docs/architecture.md](docs/architecture.md), [docs/deployment-guide.md](docs/deployment-guide.md) and [docs/minikube-helm-charts.md](docs/minikube-helm-charts.md) for more.

## Usage

### Prerequisites
- Kubernetes cluster (OpenShift recommended for OCS storage)
- Helm 3+
- Images built/pulled (see below)

### Quick Helm Install
```bash
# Basic (uses defaults, emptyDir for CDR)
helm upgrade --install aaa-proxy ./helm/radius-apisix \
  --namespace freeradius --create-namespace \
  --set namespace=freeradius \
  --set stunnel.enabled=true \
  --set cdr.enabled=true \
  --set cdr.storage.enabled=true \
  --set cdr.storage.size=5Gi \
  --set cdr.storage.storageClassName=ocs-storagecluster-ceph-rbd

# With custom values
helm upgrade --install aaa-proxy ./helm/radius-apisix -f my-values.yaml \
  --namespace freeradius --create-namespace
```

### Custom Values Example (key parts for OpenShift + mTLS + CDR)
```yaml
namespace: freeradius

apisix:
  enabled: true

stunnel:
  enabled: true
  # ... images and certs ...

cdr:
  enabled: true
  storage:
    enabled: true
    size: "5Gi"
    storageClassName: ocs-storagecluster-ceph-rbd  # OpenShift OCS
  sftp:
    enabled: false

kafka:
  enabled: true
  enterprises:
    - name: ola-electric
      apn: OLA.Electric
      deployment: ola-electric-data
      # ...
```

### Separate Paths (after separation)
- mTLS direct path: `ola-electric-data` (stunnel + socat + freeradius) — receives RADIUS packets via mTLS from central aaa-server.
- Kafka path: `ola-electric-data-consumer` — consumes Kafka events for sinks.

See [docs/deployment-guide.md](docs/deployment-guide.md) for full guide, prerequisites, verification, and OpenShift specifics.

### Build & Push Images (if needed)
See scripts/ and minikube-helm-charts/.

### Verify
```bash
kubectl get pods -n freeradius -l app=aaa-server
kubectl logs -n freeradius deploy/apisix-radius-lb -c apisix | head -20
```

## Branch

This is the dev branch with stunnel/socat mTLS support.

See main branch for historical direct RadSec configs without Kafka.

