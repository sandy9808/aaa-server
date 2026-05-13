# Traffic flow — TRex (or NAS) → Kubernetes → Redis → APISIX → FreeRADIUS

This document describes how **RADIUS Accounting** UDP traffic moves through the cluster when you run **TRex** (or any client) against the published **APISIX** entrypoint, and **exactly how Redis participates** (load balancing only).

## 1. Entry into the cluster

1. **TRex** (typically on bare metal or another network) emits **UDP/1813** toward a **reachable destination**:
   - A **`LoadBalancer` / VIP** fronting `Service/apisix-radius-lb`, or
   - A **node IP + `NodePort`**, or
   - A **pod IP** (only if routable from TRex—common with SR-IOV / secondary networks).

2. **Kubernetes networking** (`kube-proxy` iptables/ipvs or CNI dataplane) matches the destination (VIP, NodePort, or direct Pod) and **DNATs / forwards** the packet to an **APISIX** endpoint (pod IP or host port, depending on `hostNetwork` and `Service` configuration).

3. The **five-tuple** seen by APISIX is usually `(source_ip, source_udp_port, dest_ip, 1813, UDP)` — TRex often randomizes **source IP suffix** and **UDP source port** per stream, so many distinct flows hit the LB.

## 2. APISIX stream path (UDP)

1. The datagram hits **APISIX**’s stream listener on **`[::]:1813`** (IPv6) as configured in `apisix-config` ConfigMap.

2. The **`radius-lb`** stream plugin runs in **`preread`**:
   - It reads **`REDIS_HOST`** / **`REDIS_PORT`** (set by the Deployment to `redis.<namespace>.svc.cluster.local:6379`).
   - It uses **client IP** and **UDP source port** from the stream context as a **stickiness key**.

3. **No RADIUS parsing** happens in APISIX for routing: the payload is opaque UDP bytes forwarded to the chosen backend.

## 3. How Redis is used (sticky + backend pool)

Redis holds two logical structures used by `radius-lb.lua`:

### A. Backend pool — key `ip_list` (Redis LIST)

- **`ip_list`** is a **circular list of backend IPv6/IPv4 addresses** (Pod IPs as strings) that can accept RADIUS on **1813**.
- It is **not** populated by Helm automatically. You populate it with:
  - `apisix-lb/scripts/register-backends.sh` (sets `NAMESPACE` and `BACKEND_APP`, e.g. `radius-proxy` or `freeradius-backend`), or
  - The optional **CronJob** from `values.backendRegistry.sync.enabled` (same logic in-cluster).

**Round-robin assignment:** when a **new** `(client_ip, client_port)` has no sticky entry yet, the plugin **`LPOP`s** one IP from `ip_list`, then **`RPUSH`es** it to the tail (rotate), then stores the mapping (below).

### B. Sticky map — key `"<client_ip>:<client_port>"` (Redis STRING)

- For each new flow, the plugin **`SETEX`** a string value = **chosen backend IP**, TTL **600 seconds**.
- Subsequent packets with the **same** source IP and UDP source port **`GET`** the same backend → **sticky** behavior across the TTL window.

**Why stickiness:** reduces churn when backends are stateful or when you want stable hashing for debugging; with TRex randomizing ports, **many** distinct stickiness keys are created (high cardinality in Redis).

### C. Failure modes

- If **`ip_list` is empty**, the plugin cannot pick a backend → request fails (logged as no backends).
- If Redis is **slow or unreachable**, connection attempts from the plugin can fail → errors in APISIX logs.

## 4. APISIX → FreeRADIUS pod

1. After `preread`, APISIX **forwards the same UDP payload** to **`[<backend-ip>]:1813`**.

2. The receiving **FreeRADIUS** process validates the packet (shared secret, authenticator, etc.) and runs **accounting / proxy** policy.

3. **Accounting-Response** (UDP) is sourced from the FreeRADIUS pod back toward the **original client IP:port**. That return path **does not go through Redis**; it follows normal **reverse routing** to TRex or the NAS.

```mermaid
sequenceDiagram
  participant T as TRex
  participant K as Kube_SVC_or_Node
  participant A as APISIX_stream
  participant R as Redis
  participant F as FreeRADIUS_pod

  T->>K: UDP_1813_RADIUS_Request
  K->>A: forward_to_APISIX_listener
  A->>R: GET_sticky_key
  alt no_sticky
    A->>R: LPOP_ip_list
    A->>R: RPUSH_rotate
    A->>R: SETEX_sticky
  end
  A->>F: UDP_1813_same_payload
  F-->>T: UDP_Accounting_Response_direct_path
```

## 5. After FreeRADIUS (full stack mode)

When **`freeradius.stack`** is enabled, **`radius-proxy`** may **proxy** toward **`radius-et1` / `radius-et2`** (TLS + stunnel) per your ConfigMaps. That hop is **inside the cluster** (Service DNS names in the same namespace) and **does not use Redis**.

## 6. Checklist for TRex runs

| Step | Action |
|------|--------|
| 1 | Ensure `Service` target and TRex `--target` / routing align (VIP, NodePort, or pod IP). |
| 2 | **`register-backends.sh`** after pods are Ready — Redis **`ip_list`** must list live backend IPs. |
| 3 | Match **shared secret** and **RADIUS authenticator** rules on `radius-proxy` / backends. |
| 4 | Remember TRex RX “loss” often means **responses arrived on kernel NIC**, not TRex DPDK port — validate on FreeRADIUS logs. |

## See also

- [ARCHITECTURE.md](ARCHITECTURE.md) — component overview and modes.
