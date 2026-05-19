# RADIUS Traffic Flow: TRex → APISIX → FreeRADIUS Proxy → FreeRADIUS Backend (RadSec)

This document describes how **RADIUS UDP traffic** enters the cluster, gets load-balanced, translates into a secure **native RadSec (TCP/TLS)** stream, and is processed by the enterprise backends.

---

## 1. Network Path Diagram

```mermaid
sequenceDiagram
    autonumber
    participant T as TRex Generator
    participant A as APISIX Gateway
    participant P as radius-proxy (Pod)
    participant B as radius-et1 / radius-et2 (Backend Pod)

    T->>A: UDP 1813 (Accounting-Request)
    Note over T,A: Dynamic ID (0-255) + Unique IPv6 src/sport
    A->>P: UDP 1813 (Round-Robin Forwarding)
    Note over P: Proxy checks Called-Station-Id & resolves Realm
    P->>B: TCP 2084 (Native RadSec/TLS 1.2)
    Note over P,B: Direct TLS handshake using backend-tls-sc (0444)
    B-->>P: TCP 2084 (Accounting-Response over TLS)
    P-->>A: UDP 1813 (Accounting-Response)
    A-->>T: UDP 1813 (Accounting-Response)
```

---

## 2. Step-by-Step Packet Walkthrough

### Step 1: Entry into the Cluster
1. **TRex Load Generator** initiates UDP traffic on port `1813` targeting the APISIX Load Balancer VIP.
2. To achieve real-world entropy and avoid MD5 collision failures:
   * Source IP suffixes are mutated from `::1` to `::500` (representing 500 distinct clients).
   * Source UDP ports are randomized from `1025` to `65000` (representing unique 5-tuple streams).
   * RADIUS packet identifiers are cycled from `0` to `255` with matching calculated MD5 authenticators.

### Step 2: Ingress Load Balancing (APISIX)
1. APISIX stream proxy listens on UDP port `1813`.
2. APISIX load-balances the UDP datagrams across the active replicas of the `radius-proxy` service using high-performance stream routing.

### Step 3: Proxy Realm Routing (radius-proxy)
1. The `radius-proxy` receives the UDP datagram.
2. It parses the RADIUS attributes and checks the **Called-Station-Id**:
   * **`OLA.Electric`** → Routed to **`ENTERPRISE1`** realm (`radius-et1` backend).
   * **`Ather.Motors`** → Routed to **`ENTERPRISE2`** realm (`radius-et2` backend).
3. The proxy maps the request to a persistent outbound **RadSec** TCP connection over TLS 1.2:
   * **Auth Requests:** TCP port `2083`
   * **Acct Requests:** TCP port `2084`

### Step 4: Native RadSec Processing (radius-et1/radius-et2)
1. The backend FreeRADIUS server (`ola-electric` or `ather-motors`) listens directly on TCP ports `2083` and `2084` with native TLS termination enabled (zero-sidecars).
2. The backend completes the TLS 1.2 handshake using its mounted certificates (`backend-tls-sc` mounted with readable `292` permissions).
3. The decrypted RADIUS packet is processed inside the backend server, and the reply is returned over the active TCP connection.

### Step 5: Response Transmission
1. The proxy receives the RadSec response over TCP/TLS.
2. It matches the response with the originating UDP transaction (protected by a generous `response_window = 60s` to prevent any packet drops under load).
3. The proxy translates the response back to UDP and sends it through APISIX to TRex.

---

## 3. Success Indicators & Diagnostics

| Verification Metric | Target Component | Command |
| :--- | :--- | :--- |
| **Active listeners** | Backend Pods | `ss -tlnp` (Check ports 2083, 2084 bound to freeradius) |
| **Handshake success**| Proxy Pod Logs | `kubectl logs deployment/radius-proxy \| grep "Ready to process requests"` |
| **Realms routed** | Proxy Pod Logs | `kubectl logs deployment/radius-proxy \| grep "Proxy-To-Realm"` |
| **Direct response** | Backend Pod Logs | `kubectl logs deployment/ola-electric-data \| grep "Accounting-Response"` |
