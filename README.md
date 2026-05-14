# TRex RADIUS 500 TPS Load Test — Technical Reference

**Script:** `trex/trex_radius_runner.py`  
**Platform:** Baremetal TRex v3.06 (`indrahost`) with ConnectX-6 Dx NICs  
**Target:** FreeRADIUS proxy pod (SR-IOV) or APISIX load balancer  

---

## Table of Contents

1. [Architecture](#1-architecture)
2. [Packet Structure](#2-packet-structure)
3. [RADIUS Authenticator — RFC 2866](#3-radius-authenticator--rfc-2866)
4. [DPDK & MAC Address — Why the Gateway MAC](#4-dpdk--mac-address--why-the-gateway-mac)
5. [Field Engine — Per-Packet Mutations](#5-field-engine--per-packet-mutations)
6. [Proxy Routing — How FreeRADIUS Routes Traffic](#6-proxy-routing--how-freeradius-routes-traffic)
7. [How to Find the Right MAC Address](#7-how-to-find-the-right-mac-address)
8. [Configuration Reference](#8-configuration-reference)
9. [Running the Test](#9-running-the-test)
10. [Interpreting Results](#10-interpreting-results)
11. [Troubleshooting](#11-troubleshooting)
12. [File Structure](#12-file-structure)

---

## 1. Architecture

### Network Topology

```
┌──────────────────────────────────────────────────────────────────┐
│              BAREMETAL SERVER (indrahost)                        │
│                                                                  │
│  ┌──────────────────────┐     ┌──────────────────────────────┐  │
│  │ TRex STL Daemon       │     │ Linux Kernel (bond0.392)      │  │
│  │ DPDK port a2:00.0     │     │ IPv6: ...b392:200::33/64      │  │
│  │ (ConnectX-6 Dx)       │     │ Used by: ping, nc, ssh        │  │
│  └────────┬──────────────┘     └──────────────────────────────┘  │
│           │ raw Ethernet (DPDK bypasses kernel)                  │
└───────────┼──────────────────────────────────────────────────────┘
            │ Ether + Dot1Q(392) + IPv6 + UDP:1813
            ▼
┌──────────────────────────────────┐
│  Router / L3 Switch              │
│  MAC:  00:22:bd:f8:19:ff         │  ← dst_mac in TRex packets
│  IPv6: 2405:...:b392::1          │  ← Gateway for b392 subnet
│                                  │
│  Routes b392 ↔ a392 subnets      │
└──────────┬───────────────────────┘
           │
           ▼
┌────────────────────────────────────────────────────────────┐
│  OpenShift / Kubernetes Node                               │
│                                                            │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  FreeRADIUS Proxy Pod (radius-proxy)                 │  │
│  │  SR-IOV bond: 2405:...:a392:cafe::7/64               │  │
│  │  Listening: UDP :1813                                │  │
│  │                                                      │  │
│  │  Routes by Called-Station-Id:                        │  │
│  │    "OLA.Electric"  → ENTERPRISE1 → socat → stunnel   │  │
│  │    "Ather.Motors"  → ENTERPRISE2 → socat → stunnel   │  │
│  └──────────────────────────────────────────────────────┘  │
│                                                            │
│  ┌─────────────────────┐  ┌─────────────────────┐         │
│  │ ola-electric-data   │  │ ather-motors-data   │         │
│  │ (Enterprise backend)│  │ (Enterprise backend)│         │
│  └─────────────────────┘  └─────────────────────┘         │
└────────────────────────────────────────────────────────────┘
```

### Two Network Stacks on the Same Server

| Path | Used By | NIC Access | VLAN Handling |
|---|---|---|---|
| **Linux kernel** | `ping`, `nc`, `ssh` | `bond0.392` | Kernel manages VLAN tags |
| **TRex DPDK** | `trex_radius_runner.py` | Raw PCI `a2:00.0` | Script adds `Dot1Q` in packet |

These are completely independent. `nc -zuv <target> 1813` can work while TRex fails — they use different paths.

---

## 2. Packet Structure

Every packet has this exact byte layout:

```
Offset   Layer              Size    Contents
───────  ─────────────────  ──────  ──────────────────────────────────────
  0      Ethernet            14 B   dst=00:22:bd:f8:19:ff (router)
                                    src=88:e9:a4:59:8b:e4 (TRex NIC)
                                    type=0x8100 (VLAN follows)
 14      802.1Q (Dot1Q)       4 B   VID=392, type=0x86DD (IPv6)
 18      IPv6                40 B   src=2405:...:b392:200::XX (last 4B mutated)
                                    dst=2405:...:a392:cafe::7
                                    next_hdr=17 (UDP)
 58      UDP                  8 B   sport=random 1025-65000 (mutated)
                                    dport=1813
                                    checksum=HW recalculated
 66      RADIUS             ~460 B  Code=4 (Accounting-Request)
                                    Identifier=0x42 (fixed)
                                    Authenticator=MD5(...)
                                    Attributes:
                                     1: User-Name     = "IMSI@APN"
                                     8: Framed-IP     = random 10.x.x.x
                                    30: Called-Station = "OLA.Electric"
                                                     or "Ather.Motors"
                                    31: Calling-Stn   = IMSI (unique)
                                    40: Acct-Status   = Start(1) / Stop(2)
                                    44: Session-Id    = unique per stream
                                    26: VSA (3GPP)    × 15 attributes
```

### VLAN — Why It's in the Packet, Not trex_cfg.yaml

ConnectX-6 in STL mode ignores the `vlan:` field in `trex_cfg.yaml`. If you set VLAN in **both** the config and the `Dot1Q` layer, packets get double-tagged and FreeRADIUS sees garbage.

**Rule: VLAN goes in the Scapy packet only. Remove `vlan:` from trex_cfg.yaml.**

---

## 3. RADIUS Authenticator — RFC 2866

This is the #1 cause of the `"invalid Request Authenticator"` error.

### For Accounting-Request (Code=4)

The authenticator is **NOT random**. It must be:

```python
authenticator = MD5(
    Code(1B) + Identifier(1B) + Length(2B)   # 4 bytes header
    + 16_zero_bytes                           # placeholder
    + All_Attributes                          # TLV list
    + SharedSecret                            # from clients.conf
)
```

The script computes this correctly:

```python
header = struct.pack("!BBH", 4, identifier, radius_length)
authenticator = hashlib.md5(
    header + b'\x00'*16 + bytes(attrs) + shared_secret
).digest()
```

### Why the RADIUS Identifier is NOT Randomized

The MD5 authenticator includes the Identifier byte. If TRex's Field Engine changes the Identifier at runtime (after the authenticator was pre-computed), the hash becomes invalid. FreeRADIUS rejects every packet.

**Solution:** Keep Identifier fixed at `0x42`. Traffic uniqueness comes from randomized IPv6 src suffix (500 clients) + UDP source port (1025–65000).

### Shared Secret Must Match Exactly

The `--secret` value must match FreeRADIUS `clients.conf` **byte-for-byte**:

```bash
# Check on FreeRADIUS pod:
grep secret /etc/freeradius/clients.conf
# → secret = testing123
```

Default in the script: `testing123`

---

## 4. DPDK & MAC Address — Why the Gateway MAC

### How Normal Linux Sends a Packet

```
ping6 2405:...:a392:cafe::7
  → kernel: ip -6 route get → "via 2405:...:b392::1"
  → kernel: NDP lookup → gateway MAC = 00:22:bd:f8:19:ff
  → builds Ethernet frame with dst_mac = gateway
```

### How TRex DPDK Sends a Packet

TRex owns the NIC at PCI level. **No kernel involvement** means:

- ❌ No ARP/NDP (can't resolve MACs)
- ❌ No routing table (can't find next-hop)
- ❌ No VLAN handling (must add Dot1Q manually)

You provide `dst_mac` explicitly. The rule is:

```
Same subnet    → dst_mac = target's own MAC
Different subnet → dst_mac = router/gateway MAC
```

### Current Subnet Math

```
TRex NIC:    2405:200:5f02:b392::/64  (subnet b392)
FreeRADIUS:  2405:200:5f02:a392::/64  (subnet a392)

b392 ≠ a392 → different subnet → dst_mac = router MAC = 00:22:bd:f8:19:ff
```

---

## 5. Field Engine — Per-Packet Mutations

The TRex Field Engine runs in DPDK hardware — zero Python overhead per packet:

```python
# 1. IPv6 src suffix cycles 1→500→1→... (simulates 500 clients)
STLVmFlowVar(name="src_suffix", min_value=1, max_value=500, size=4, op="inc")
STLVmWrFlowVar(fv_name="src_suffix", pkt_offset=38)  # last 4B of IPv6 src

# 2. UDP source port randomized (unique 5-tuple per flow)
STLVmFlowVar(name="sport", min_value=1025, max_value=65000, size=2, op="random")
STLVmWrFlowVar(fv_name="sport", pkt_offset=58)

# 3. UDP checksum recalculated in NIC hardware (mandatory for IPv6)
STLVmFixChecksumHw(l3_offset=18, l4_offset=58, l4_type=L4_TYPE_UDP)
```

### Byte Offset Map

```
Offset 0   → Ethernet (14 B)
Offset 14  → Dot1Q    ( 4 B)
Offset 18  → IPv6     (40 B)   src at 26, last 4 bytes at 38
Offset 58  → UDP      ( 8 B)   sport at 58
Offset 66  → RADIUS   (var)    code=66, id=67
```

---

## 6. Proxy Routing — How FreeRADIUS Routes Traffic

### Proxy Pod Routing Logic (from `proxy-dummy` ConfigMap)

```
Incoming Accounting-Request on :1813
    ↓
preacct {
    if Called-Station-Id == "OLA.Electric"
        → Proxy-To-Realm = ENTERPRISE1
        → home_server ::1:11814 (socat → stunnel → ola-electric-data)

    elsif Called-Station-Id == "ather.motors"
        → Proxy-To-Realm = ENTERPRISE2
        → home_server ::1:11815 (socat → stunnel → ather-data)
}
```

### ⚠️ Case Sensitivity

The FreeRADIUS config checks `"ather.motors"` (lowercase) but production PCAPs show `"Ather.Motors"` (mixed case). The script sends `"Ather.Motors"` to match production.

**If Ather traffic isn't being routed to ENTERPRISE2**, update your FreeRADIUS config:

```diff
- elsif (&Called-Station-Id == "ather.motors")
+ elsif (&Called-Station-Id == "Ather.Motors")
```

### Stream Distribution

The script creates 4 streams at equal PPS (125 each for 500 total):

| Stream | Called-Station-Id | Acct-Status | Routed To |
|---|---|---|---|
| `ola_start` | OLA.Electric | Start (1) | ENTERPRISE1 |
| `ola_stop` | OLA.Electric | Stop (2) | ENTERPRISE1 |
| `ather_start` | Ather.Motors | Start (1) | ENTERPRISE2 |
| `ather_stop` | Ather.Motors | Stop (2) | ENTERPRISE2 |

Each stream has a **unique IMSI**, **User-Name** (`IMSI@APN`), **Session-Id**, and **Framed-IP** — matching production PCAP diversity.

---

## 7. How to Find the Right MAC Address

### Universal Method (2 commands)

```bash
# Step 1: Find the next-hop
ip -6 route get <TARGET_IP>
# Output: "via 2405:...:b392::1 dev bond0.392" → next-hop is the "via" address
# If no "via": target is on-link → next-hop = target IP itself

# Step 2: Look up that next-hop's MAC
ip -6 neigh show | grep <NEXT_HOP>
# Output: "... lladdr 00:22:bd:f8:19:ff ..." → this is your dst_mac
```

### Scenario Table

| Scenario | Target IP | dst_mac | Why |
|---|---|---|---|
| Current SR-IOV pod | `...a392:cafe::7` | `00:22:bd:f8:19:ff` | Different subnet → router |
| New SR-IOV pod (same subnet) | `...a392:cafe::8` | `00:22:bd:f8:19:ff` | Same router, same subnets |
| APISIX VIP on a392 | `...a392:apisix::1` | `00:22:bd:f8:19:ff` | Still different subnet |
| APISIX VIP on b392 | `...b392:apisix::1` | APISIX's own MAC | Same subnet → direct |

**Key insight:** As long as TRex is on `b392` and the target is on `a392`, dst_mac is **always** `00:22:bd:f8:19:ff` regardless of target IP.

---

## 8. Configuration Reference

### CLI Arguments

| Argument | Default | Description |
|---|---|---|
| `--server` | `127.0.0.1` | TRex daemon IP |
| `--target` | `2405:200:5f02:a392:cafe::7` | Target IPv6 (FreeRADIUS / APISIX) |
| `--src-ip` | `2405:200:5f02:b392:200::33` | TRex source IPv6 (bond0.392) |
| `--src-mac` | `88:e9:a4:59:8b:e4` | TRex port 0 MAC (ConnectX-6) |
| `--dst-mac` | `00:22:bd:f8:19:ff` | Router MAC (L2 next-hop) |
| `--vlan` | `392` | 802.1Q VLAN ID |
| `--secret` | `testing123` | RADIUS shared secret |
| `--pps` | `500` | Total PPS (split across 4 streams) |
| `--duration` | `300` | Test duration in seconds |
| `--port` | `0` | TRex NIC port index |

### trex_cfg.yaml

```yaml
# /etc/trex_cfg_radius.yaml — NO vlan field!
- version: 2
  interfaces: ['a2:00.0', 'a2:00.1']
  port_info:
      - ip: 10.59.52.227
        default_gw: 10.59.52.231
      - ip: 10.59.52.228
        default_gw: 10.59.52.231
  set_cpu_affinity: true
  worker_threads: [32,33,34,35]
  platform:
      master_thread_id: 0
      latency_thread_id: 1
      dual_if:
        - socket: 1
          threads: [32,33,34,35]
```

---

## 9. Running the Test

### Start TRex Daemon (Terminal 1)

```bash
cd /opt/trex/v3.06
./t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml
```

### Run Load Test (Terminal 2)

```bash
cd /opt/trex/v3.06

# Basic run (all defaults)
python3 trex_radius_runner.py

# Custom target + duration
python3 trex_radius_runner.py \
  --target 2405:200:5f02:a392:cafe::7 \
  --secret testing123 \
  --pps 500 \
  --duration 300

# Hit APISIX load balancer instead
python3 trex_radius_runner.py \
  --target <APISIX_VIP> \
  --dst-mac <GATEWAY_MAC>
```

### Verify on FreeRADIUS Pod

```bash
# Check packets arriving
tcpdump -i sriov-bond udp port 1813 -c 10 -nn

# Watch proxy routing (look for "Sending Accounting-Response")
tail -f /var/log/freeradius/radius.log

# Verify both enterprise backends receive traffic
kubectl -n freeradius logs deployment/radius-proxy -c freeradius | \
  grep -c "Proxy-To-Realm"
```

---

## 10. Interpreting Results

### Expected Output

```
════════════════════════════════════════════════════════════════
  FINAL RESULTS
════════════════════════════════════════════════════════════════
  Duration       : 302.1s
  TX Packets     : 150,000       ← 500 PPS × 300s ✓
  RX Packets     : 22,518        ← Network noise (ARP/ND)
  Avg TX PPS     : 497           ← Close to 500 ✓
  Packet Loss    : 85.0%         ← EXPECTED (see below)

  OLA-Start      : TX=37,500  RX=0
  OLA-Stop       : TX=37,500  RX=0
  Ather-Start    : TX=37,500  RX=0
  Ather-Stop     : TX=37,500  RX=0
```

### Why "85% Packet Loss" Is Normal

```
TRex DPDK (port a2:00.0)  ────→  Router  ────→  FreeRADIUS
   sends here                       │                │
                                    │         Accounting-Response
                                    ◄────────────────┘
                                    │
                                    ▼
                              bond0.392 (kernel)   ← Response arrives HERE
                              NOT on DPDK port!
```

RADIUS responses go to the **kernel** interface (`bond0.392`), not back to TRex's DPDK port. TRex never sees the responses → reports "loss". This is by design.

**The authoritative success metric is FreeRADIUS logs**, not TRex RX.

### What to Check

| What | Where | Command |
|---|---|---|
| Packets sent at 500 PPS | TRex output | Look at `Avg TX PPS` |
| Packets arriving | FreeRADIUS pod | `tcpdump -i sriov-bond udp port 1813 -c 5` |
| Packets accepted | FreeRADIUS logs | `grep "Sending Accounting-Response"` |
| Proxy routing works | FreeRADIUS logs | `grep "Proxy-To-Realm"` |
| Enterprise backends receive | Backend pod logs | Check stunnel/socat/backend FreeRADIUS |

---

## 11. Troubleshooting

### "invalid Request Authenticator / shared secret incorrect"

| Cause | Fix |
|---|---|
| `os.urandom(16)` as authenticator | Use RFC 2866 MD5 computation (already fixed) |
| Field Engine randomizes RADIUS Identifier | Removed — Identifier stays fixed at `0x42` |
| Secret mismatch (`testing123` vs `testing 123`) | `grep secret clients.conf` and match exactly |

### No packets at FreeRADIUS (tcpdump shows nothing)

1. Wrong dst_mac: `ip -6 route get <TARGET>` + `ip -6 neigh show`
2. Double VLAN: Remove `vlan:` from `trex_cfg.yaml`
3. TRex not sending: Run `./trex-console` → `tui` → check TX PPS

### "Failing proxied request... lack of response from home server"

The proxy→backend chain is broken (socat→stunnel→backend):

```bash
# On the proxy pod:
ss -ulnp | grep 11814       # socat listening?
kubectl logs -c stunnel-et3  # TLS errors?
nc -zv radius-et1.freeradius.svc.cluster.local 2084  # backend reachable?
```

### ModuleNotFoundError: No module named 'trex'

```bash
cd /opt/trex/v3.06 && python3 trex_radius_runner.py
```

---

## 12. File Structure

```
radius-500tps-system/
├── README.md                              # This document
├── ARCHITECTURE.md                        # System architecture overview
├── deploy.sh                              # Cluster deployment script
├── add-cluster.sh                         # Multi-cluster registration
├── remove-cluster.sh                      # Cluster deregistration
├── list-clusters.sh                       # List registered clusters
│
├── trex/
│   ├── trex_radius_runner.py              # ★ RADIUS load test script
│   ├── trex_cfg.yaml                      # TRex daemon config (no VLAN!)
│   ├── radius-client.txt                  # Production PCAP decoded samples
│   └── pcap_replay.sh                     # Alternative: raw PCAP replay
│
├── k8s/
│   ├── 01-namespace.yaml                  # Namespace definition
│   ├── 02-freeradius-configmap.yaml        # FreeRADIUS config
│   ├── 03-freeradius-deployment.yaml       # FreeRADIUS deployment
│   ├── 04-apisix-configmap.yaml            # APISIX config
│   ├── 05-apisix-deployment.yaml           # APISIX deployment
│   ├── 06-register-apisix-routes.sh        # Route registration
│   ├── 07-prometheus.yaml                  # Monitoring stack
│   ├── 09-apisix-lua-plugins.yaml          # Lua plugins ConfigMap
│   ├── 10-apisix-scaler-rbac.yaml          # Auto-scaler RBAC
│   └── 11-cluster-registry.yaml            # Multi-cluster registry
│
├── apisix-lb/                             # ★ APISIX RADIUS UDP Load Balancer
│   ├── deploy.sh                          # One-click deploy/delete/status
│   ├── README.md                          # LB architecture documentation
│   ├── templates/
│   │   ├── 01-redis.yaml                  # Redis for backend IP registry
│   │   ├── 02-apisix-config.yaml          # APISIX stream proxy (UDP:1813)
│   │   ├── 03-radius-lb-plugin.yaml       # Lua plugin (Redis sticky routing)
│   │   ├── 04-apisix-route.yaml           # Stream route definition
│   │   ├── 05-apisix-deployment.yaml      # APISIX deployment (hostNetwork)
│   │   ├── 06-apisix-service.yaml         # MetalLB LoadBalancer service
│   │   ├── 07-freeradius-backend.yaml     # FreeRADIUS backend pods
│   │   └── 08-metallb-pool.yaml           # MetalLB IP allocation
│   └── scripts/
│       ├── register-backends.sh           # Push pod IPs to Redis
│       ├── prewarm-lb.sh                  # Gradual ramp-up (10→500 PPS)
│       └── collect-logs.sh               # Manager-ready log report
│
└── apisix-plugins/
    ├── radius-metrics-endpoint.lua         # Prometheus metrics endpoint
    └── radius-traffic-metrics.lua          # Traffic metrics collector
```

---

## 13. APISIX RADIUS Load Balancer (New)

The `apisix-lb/` directory provides a single-IP UDP load balancer using the same architecture as the iperf load testing setup from the `indradhanus/iperf` repo.

### Architecture

```
TRex (500 TPS)
     │ UDP:1813
     ▼
┌────────────────────────────────────────────────┐
│  APISIX (hostNetwork, MetalLB VIP)             │
│  Image: iperf_edge/apisix:3.11                 │
│  Plugin: radius-lb.lua                         │
│    → Redis lookup: client_ip:port → backend    │
│    → Sticky routing with 600s TTL              │
└──────┬──────────────┬──────────────┬───────────┘
       │              │              │
       ▼              ▼              ▼
  FreeRADIUS-1   FreeRADIUS-2   FreeRADIUS-3
  (2 CPU, 1Gi)   (2 CPU, 1Gi)   (2 CPU, 1Gi)
```

### Quick Deploy

```bash
cd apisix-lb/

# Deploy everything (Redis → APISIX → FreeRADIUS)
./deploy.sh apply

# Register backend IPs in Redis
./scripts/register-backends.sh

# Prewarm the LB (gradual ramp: 10→50→100→250→500 PPS)
./scripts/prewarm-lb.sh

# Get the LB IP
kubectl -n radius-lb get svc apisix-radius-lb

# Run full test from TRex
python3 /opt/trex/v3.06/trex_radius_runner.py \
  --target <LB_IP> \
  --dst-mac 00:22:bd:f8:19:ff \
  --pps 500 --duration 300

# Collect logs for manager review
./scripts/collect-logs.sh
```

### Crash Protection Measures

| Protection | How |
|---|---|
| Generous resources | 2 CPU, 1Gi RAM per FreeRADIUS pod (vs 1 CPU, 512Mi before) |
| Liveness tolerance | `failureThreshold: 5` — allows 5 probe failures before restart |
| PDB | `minAvailable: 2` — at least 2 pods always running |
| Pod anti-affinity | Spread across different nodes |
| Prewarming | Gradual ramp prevents cold-start overload |
| Sticky routing | Same client always hits same backend (prevents thundering herd) |

---

## References

- [TRex STL Manual](https://trex-tgn.cisco.com/trex/doc/trex_stateless.html)
- [RFC 2866 — RADIUS Accounting](https://datatracker.ietf.org/doc/html/rfc2866)
- [FreeRADIUS Proxy](https://wiki.freeradius.org/guide/proxy)

---

## 14. Frequently Asked Questions (FAQs) & Gotchas

### APISIX Pod OOMKilled & CrashLoopBackOff
**Q:** Why does my APISIX pod immediately crash with `OOMKilled` on baremetal nodes?
**A:** By default, APISIX sets `worker_processes` to `auto`, which spawns one Nginx worker per physical CPU core. On a massive baremetal node (e.g., 256 cores), this creates hundreds of Lua VMs and instantly exceeds the pod's memory limit. 
*Fix:* Explicitly set `worker_processes: 4` (or whatever matches your CPU limit) in the `nginx_config` block of your APISIX configmap to prevent excessive worker spawning.

### SR-IOV Networking
**Q:** Should I add the SR-IOV network annotation (`k8s.v1.cni.cncf.io/networks: sriov-bond`) to the APISIX pod?
**A:** **No.** The APISIX deployment runs with `hostNetwork: true`, meaning it shares the host node's network interfaces directly (including any SR-IOV interfaces already on the node). Adding the annotation causes CNI conflicts because Multus tries to inject a Virtual Function into a pod network namespace that APISIX isn't using.
*Note:* Redis does not need SR-IOV either. Standard `ClusterIP` is sufficient for Redis. You *do* need SR-IOV on the FreeRADIUS backend pods if they require baremetal performance and do not use `hostNetwork`.

### APISIX `apisix.yaml` Error in Standalone Mode
**Q:** Why do I see `failed to read local file /usr/local/apisix/conf/apisix.yaml, apisix.yaml key: services` in my APISIX logs?
**A:** When APISIX runs in standalone mode (`config_provider: yaml`), it requires the `apisix.yaml` file to end with the literal text `#END` on a new line. If this is missing, the config parser assumes the file is corrupted. Add `#END` to the bottom of the configmap.

### Redis Functionality in the FreeRADIUS Deployment
**Q:** How does Redis fit into this architecture?
**A:** Redis serves as the central **Backend Registry** and **Sticky Session Cache**:
1. **Registry:** FreeRADIUS backend pod IPs change when they restart. A script/CronJob (`register-backends.sh`) regularly queries the Kubernetes API for the current IPs and saves them in Redis.
2. **Sticky Sessions:** APISIX looks up client IPs in Redis. If a client is new, APISIX assigns a FreeRADIUS backend and stores the mapping in Redis with a TTL (e.g., 600s). Subsequent packets from that client are routed to the same backend.
*Action Required:* You must run `apisix-lb/scripts/register-backends.sh` after deployment to populate Redis, otherwise APISIX will drop all traffic!
