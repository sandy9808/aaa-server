# TRex RADIUS 500 TPS Load Test — Technical Reference

**Script:** `trex/trex_radius_runner.py`  
**Platform:** Baremetal TRex v3.06 (`indrahost`) with ConnectX-6 Dx NICs  
**Target:** APISIX load balancer fronting the FreeRADIUS Proxy pod  

---

## Table of Contents

1. [Architecture](#1-architecture)
2. [Packet Structure](#2-packet-structure)
3. [RADIUS Authenticator — RFC 2866](#3-radius-authenticator--rfc-2866)
4. [DPDK & MAC Address — Why the Gateway MAC](#4-dpdk--mac-address--why-the-gateway-mac)
5. [Field Engine — Per-Packet Mutations](#5-field-engine--per-packet-mutations)
6. [Proxy & Backend RadSec Routing](#6-proxy--backend-radsec-routing)
7. [Running the Test](#7-running-the-test)
8. [Interpreting Results](#8-interpreting-results)
9. [Troubleshooting](#9-troubleshooting)
10. [File Structure](#10-file-structure)

---

## 1. Architecture

### Network Topology (Native RadSec / Zero-Sidecars)

The legacy `stunnel` and `socat` sidecar layers have been fully eliminated. The architecture runs end-to-end native **RADIUS over TLS (RadSec)** within the FreeRADIUS engine, terminating TLS handshakes directly:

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
│  │  APISIX Gateway (stream route)                       │  │
│  │  Receives UDP :1813                                  │  │
│  │  Loads Balances across Proxy Pods                    │  │
│  └──────────────────┬───────────────────────────────────┘  │
│                     │                                      │
│                     ▼ (UDP)                                │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  FreeRADIUS Proxy Pod (radius-proxy)                 │  │
│  │  Acts as a RadSec Client                             │  │
│  │  Routes by Called-Station-Id:                        │  │
│  │    "OLA.Electric"  → ENTERPRISE1 → RadSec (TCP/TLS)  │  │
│  │    "Ather.Motors"  → ENTERPRISE2 → RadSec (TCP/TLS)  │  │
│  └──────────┬─────────────────────────────────┬─────────┘  │
│             │ (RadSec TCP:2084)               │ (RadSec TCP:2084)
│             ▼                                 ▼            │
│  ┌─────────────────────┐        ┌─────────────────────┐    │
│  │ ola-electric-data   │        │ ather-motors-data   │    │
│  │ (Enterprise backend)│        │ (Enterprise backend)│    │
│  │ Native RadSec TLS   │        │ Native RadSec TLS   │    │
│  └─────────────────────┘        └─────────────────────┘    │
└────────────────────────────────────────────────────────────┘
```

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
                                    dst=2405:...:a392:cafe::7 (APISIX VIP)
                                    next_hdr=17 (UDP)
 58      UDP                  8 B   sport=random 1025-65000 (mutated)
                                    dport=1813
                                    checksum=HW recalculated
 66      RADIUS             ~460 B  Code=4 (Accounting-Request)
                                    Identifier=0x00-0xFF (cycled to avoid conflicts)
                                    Authenticator=MD5(...)
                                    Attributes:
                                     1: User-Name     = "IMSI@APN"
                                     8: Framed-IP     = random 10.x.x.x
                                    30: Called-Station = "OLA.Electric" or "Ather.Motors"
                                    31: Calling-Stn   = IMSI (unique)
                                    40: Acct-Status   = Start(1) / Stop(2)
                                    44: Session-Id    = unique per stream
                                    26: VSA (3GPP)    × 15 attributes
```

---

## 3. RADIUS Authenticator — RFC 2866

Accounting-Request (Code=4) authenticators are computed in the python script according to RFC specifications:

```python
header = struct.pack("!BBH", 4, identifier, radius_length)
authenticator = hashlib.md5(
    header + b'\x00'*16 + bytes(attrs) + shared_secret
).digest()
```

### Uniqueness and ID Cycles
Under peak loads of 500 TPS, using a static Identifier leads to packet conflicts. The script cycles through **256 distinct Identifiers (0-255)**, computing a matching authenticating MD5 hash for each packet dynamically.

---

## 4. DPDK & MAC Address — Why the Gateway MAC

TRex bypasses the Linux kernel entirely and talks directly to the Mellanox NICs via DPDK:
- **No ARP/NDP:** DPDK cannot dynamically query neighbor MACs.
- **Explicit MAC Mapping:** Because the target (APISIX VIP) is on a different subnet (`a392`) than TRex (`b392`), you must specify the **router next-hop MAC** (`00:22:bd:f8:19:ff`) as the `dst_mac`.

---

## 5. Field Engine — Per-Packet Mutations

The TRex Field Engine runs in hardware ASIC to guarantee zero latency at high rates:

```python
# 1. Simulates 500 distinct clients
STLVmFlowVar(name="src_suffix", min_value=1, max_value=500, size=4, op="inc")
STLVmWrFlowVar(fv_name="src_suffix", pkt_offset=38)  # last 4B of IPv6 src

# 2. UDP source port randomized for multi-core RSS distribution
STLVmFlowVar(name="sport", min_value=1025, max_value=65000, size=2, op="random")
STLVmWrFlowVar(fv_name="sport", pkt_offset=58)

# 3. Recalculate checksum in hardware
STLVmFixChecksumHw(l3_offset=18, l4_offset=58, l4_type=L4_TYPE_UDP)
```

---

## 6. Proxy & Backend RadSec Routing

The `radius-proxy` acts as a RadSec client and translates UDP packets into RadSec (TCP/TLS) connections.

```
Incoming UDP (1813)
  ↓
Realm Check:
  "OLA.Electric"  → Realm ENTERPRISE1 → RadSec TCP/TLS :2084 (radius-et1)
  "Ather.Motors"  → Realm ENTERPRISE2 → RadSec TCP/TLS :2084 (radius-et2)
```

Both sides share a common Trust Root (`ca.pem`). Pinned TLS 1.2, explicit ciphers, and a `fragment_size = 8192` bypass OpenSSL 3.x payload errors, and both secrets are mounted with `0444` (`defaultMode: 292`) readability permissions so that the non-root `freerad` user can complete handshakes.

---

## 7. Running the Test

### Step 1: Start TRex Daemon (Terminal 1)
```bash
cd /opt/trex/v3.06
sudo ./t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml
```

### Step 2: Launch the 6-Hour Endurance Test (Terminal 2)
```bash
python3 trex/trex_radius_runner.py \
  --target <APISIX_VIP_IP> \
  --secret testing123 \
  --pps 500 \
  --duration 21600
```

---

## 8. Interpreting Results

RADIUS responses return to the **Linux Kernel subnet interface** (`bond0.392`) and not to the TRex DPDK bypass ring. Consequently, TRex will show **100% RX Loss** by design. 

The success of the deployment must be monitored using **FreeRADIUS logs**:

```bash
# Monitor proxy routing
kubectl logs -n radius-system deployment/radius-proxy -f

# Verify backend accounting processing
kubectl logs -n radius-system deployment/ola-electric-data -f
```

---

## 9. Troubleshooting

### "Failed in proxy send with OpenSSL error 167772431"
* **Cause:** The backend pods cannot read their secret certificates due to standard Kubernetes `0440` root restrictions.
* **Fix:** Verify `stack-deployments-services.yaml` maps the secret using `defaultMode: 292` (octal `0444`).

### "Ignoring request ... from unknown client"
* **Cause:** The backend `clients.conf` is configured to only allow UDP traffic.
* **Fix:** Confirm `clients.conf` contains `proto = *` under the client settings to accept TCP/RadSec connections.

---

## 10. File Structure

```
radius-500tps-system/
├── README.md                              # This document
├── ARCHITECTURE.md                        # High Level Architecture Design
│
├── trex/
│   ├── trex_radius_runner.py              # RADIUS load test runner script
│   ├── trex_cfg.yaml                      # TRex daemon config
│   ├── radius-client.txt                  # Reference client templates
│   └── pcap_replay.sh                     # Raw pcap replayer script
│
└── helm/
    └── radius-apisix/                     # Unified Helm Chart
        ├── Chart.yaml                     # Helm Metadata
        ├── values.yaml                    # System configuration values
        ├── docs/
        │   └── TRAFFIC-FLOW.md            # Packet-flow sequence document
        └── templates/
            ├── apisix/                    # APISIX Load Balancer resources
            └── freeradius/                # FreeRADIUS Proxy & Backend resources
```
