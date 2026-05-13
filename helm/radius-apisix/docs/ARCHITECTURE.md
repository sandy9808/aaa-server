# Architecture — `radius-apisix` Helm chart

This chart deploys a **UDP RADIUS accounting path** (port **1813**) through **APISIX in stream mode**, optional **Redis-backed sticky routing**, and either a **full FreeRADIUS proxy stack** or **lightweight accounting backends**.

## High-level components

```mermaid
flowchart TB
  subgraph external [Outside_cluster]
    TRex[TRex_or_clients]
    Router[L3_router]
  end
  subgraph k8s [Kubernetes_namespace]
    SVC[Service_apisix_radius_lb]
    APISIX[APISIX_stream_pods]
    REDIS[(Redis)]
    FRPROXY[radius_proxy_and_or_backends]
  end
  TRex --> Router
  Router --> SVC
  SVC --> APISIX
  APISIX --> REDIS
  APISIX --> FRPROXY
```

| Component | Role |
|-----------|------|
| **Service `apisix-radius-lb`** | Stable virtual IP / NodePort / in-cluster ClusterIP for UDP `:1813` toward APISIX pods. Type is `values.service.apisixLb.type` (e.g. `LoadBalancer` when your cloud or external LB assigns an address). |
| **APISIX (stream)** | Listens on UDP `1813`, runs the **`radius-lb`** Lua plugin in `preread`, forwards datagrams to a chosen FreeRADIUS pod. |
| **Redis** | Registry of **backend pod IPs** (`ip_list`) and **per-client sticky map** (`<client_ip>:<udp_sport>` → backend IP). Not used for RADIUS application logic—only for LB routing. |
| **FreeRADIUS** | Either **`freeradius.stack`** (proxy + enterprise simulators) or **`freeradiusBackend`** (simple accounting pods). |

## Two deployment shapes

### A — Full stack (`freeradius.stack.enabled: true`)

```mermaid
flowchart LR
  subgraph proxy [Proxy_path]
    RP[radius_proxy]
    ET1[radius_et1_svc]
    ET2[radius_et2_svc]
  end
  APISIX2[APISIX] --> RP
  RP --> ET1
  RP --> ET2
```

Traffic that reaches **`radius-proxy`** is processed per `proxy-dummy` / `sites-enabled` policy (realm routing, attribute rewrite, etc.), then proxied toward internal Services **`radius-et1`** / **`radius-et2`** over TLS/stunnel as in your export.

### B — Lab backends only (`freeradius.stack.enabled: false`, `freeradiusBackend.enabled: true`)

```mermaid
flowchart LR
  APISIX3[APISIX] --> FB1[FreeRADIUS_backend_pod]
  APISIX3 --> FB2[FreeRADIUS_backend_pod]
```

APISIX load-balances across **multiple** minimal FreeRADIUS pods; Redis **`ip_list`** should list their Pod IPs (see `register-backends.sh` / CronJob).

## What this chart does not install

- **MetalLB / cloud LB controllers** — you bring your own way to expose `Service` type `LoadBalancer` or use `NodePort` / `hostNetwork` + external routing.
- **Namespace and ServiceAccount** — created out-of-band; referenced by `values.serviceAccount.name`.

## Related documents

- [TRAFFIC-FLOW.md](TRAFFIC-FLOW.md) — packet path when TRex (or NAS) sends traffic into the cluster and how Redis keys are used.
