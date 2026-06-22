# Minikube — `radius-minikube` umbrella chart

Helm umbrella wrapping `helm/radius-apisix` (v0.7.0+) with minikube-specific overrides and **load generator enabled**.

New in 0.7: `cdr` processor (Phase 2 with sFTP), enterprise `sinks` (log | http/https Phase 2 REST | radius), `freeradius.egress.radiusDestinations` for RADIUS fanout, stunnel+socat sidecars for secure outgoing RadSec with mTLS (by default: separate Secrets; provide base64 in values file, chart creates Secrets on helm install. No kubectl needed).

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
| `aaa-server` | `sandy007x/freeradius-kafka` | Heart — RADIUS + Kafka publish + stunnel/socat for outgoing RadSec |
| `kafka-broker` | `bitnamilegacy/kafka` | Event bus (decouples producer/consumers) |
| `apisix-radius-lb` | `apache/apisix` | UDP :1813 LB |
| `radius-load` | `sandy007x/radius-load` | radclient (sleep ∞; exec load on demand) |
| `*-data` | `bitnamilegacy/kafka` + stunnel/socat + freeradius | Per-APN: Kafka consumer + stunnel/socat for outgoing secure connections |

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
| socat (sidecar) | — | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/aaa/alpine/socat:v2` |
| stunnel (sidecar) | — | `devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/aaa/dweomer/stunnel:v2` |

Build & push (core images):

```bash
./scripts/build-freeradius-kafka.sh
./scripts/build-radius-load.sh
docker push docker.io/sandy007x/radius-load:1.0.0
```

Stunnel/socat use the internal Jio registry images directly (see `stunnel.*Image` in values).

## Why Kafka broker + stunnel/socat?

`aaa-server` publishes once to a **topic** for async eventing (CDRs, logging, multi-consumer fan-out). For secure outgoing connections to enterprise APNs (RadSec), both `aaa-server` and `*-data` pods run stunnel + socat sidecars (using internal Jio images).

This gives the best of both: durable async bus + encrypted outgoing RADIUS where required. Direct UDP would require per-APN stunnel configs and block on downstream.

## Current Data Flow (with stunnel/socat for mTLS RadSec)

1. Source (e.g. radius-load or real GW) sends **UDP Accounting-Request** to `apisix-radius-lb:1813` (UDP, IPv6).

2. APISIX (stream LB) forwards the UDP packet to `aaa-server:1813` (UDP).

3. FreeRADIUS in `aaa-server` container:
   - Receives on UDP 1813.
   - Runs preacct + accounting (kafka module + proxy to stunnel realm).
   - Proxies the packet to local **UDP 18130** (configured via home_server stunnel-out in radiusd.conf, using Proxy-To-Realm).

4. `socat` sidecar in aaa-server:
   - `socat UDP4-LISTEN:18130,fork TCP4:127.0.0.1:18131`
   - UDP-to-TCP conversion (local loopback; 127.0.0.1 used to avoid [::1] resolution issues in containers).

5. `stunnel` sidecar in aaa-server (client mode):
   - Listens on 127.0.0.1:18131.
   - Initiates **mTLS** (client cert + key + CAfile from mounted `stunnel-client-certs` Secret at /stunnel/client-certs) to the enterprise service (TLS over TCP).

6. `stunnel` in enterprise APN pod (`ola-electric-data` etc.) — server mode `[radius-acct-in]`:
   - Listens on [::]:1813 (TCP).
   - Accepts mTLS connection (verifies client cert using CA from `stunnel-server-certs` Secret at /stunnel/server-certs, `requireCert=yes`, `verifyChain=yes`).
   - Forwards to local 127.0.0.1:18132.

7. `socat` sidecar in enterprise pod:
   - `socat TCP4-LISTEN:18132,fork UDP4:127.0.0.1:1813`
   - TCP-to-UDP conversion.

8. FreeRADIUS (or sink dispatch) in enterprise pod receives the **UDP** packet on 1813, processes it (accounting, detail, multi-sink http/https/radius etc.).

9. (Optional) Enterprise can have further outgoing via its `[radius-out]` stunnel client section if configured.

**Notes:**
- UDP <-> TCP conversion is done by socat sidecars on both ends so stunnel (TCP/TLS only) can handle it.
- Kafka path still runs in parallel for eventing/logging/CDR (aaa-server publishes to Kafka topic).
- mTLS uses separate Secrets (server-certs for listener/require, client-certs for initiators on aaa-server and enterprise).
- stunnel.conf uses global `foreground = yes` + `output = /dev/stdout` (main branch reference style). External listeners IPv6 capable.
- Internal always uses IPv4 127.0.0.1 in current templates.

## Enterprise log masking

PII masking (User-Name, Calling-Station-Id, NAS/Framed IPs) is implemented at **aaa-server** FreeRADIUS level (`update request` attributes before kafka + detail). Masked data appears in aaa-server logs, the Kafka topic, and all enterprise consumers/sinks. APN remains clear for routing. See masking-account-info.md.

The pods also include stunnel + socat for outgoing secure (RadSec) connections.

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