# TRex RADIUS Load Test Script — Complete Explanation

**Script:** `radload.py` (single self-contained file)  
**Purpose:** Generate production-grade RADIUS Accounting-Request traffic at **500 TPS** (or any rate) that closely mimics real 4G/5G IoT device behavior.  
**Target Use Case:** Load testing the Kubernetes-native AAA RADIUS Accounting Proxy (Indradhanus Network Cloud / Jio Platforms IoT Enterprise).

---

## 1. Overview & Why This Script Exists

Traditional load testers (iperf, hping, simple Python loops) produce unrealistic RADIUS traffic:
- Same packet repeated millions of times
- No proper session lifecycle (Start → Interim → Stop)
- Invalid or missing 3GPP VSAs
- No dual-stack IPv6 attributes
- Predictable identifiers → RADIUS server sees only 1 "client"

This script solves all of the above by:

| Feature                        | Why It Matters for Production Testing                  |
|--------------------------------|---------------------------------------------------------|
| Real PCAP-derived attributes   | Matches exactly what real PGW/SGW sends                |
| Dual-stack (Attr 96 + 97)      | Tests your proxy's IPv6 handling                       |
| 3 real APNs + weighted mix     | OLA.Electric, Ather.Motors, JIOCIOT2                   |
| 256 unique RADIUS identifiers  | Simulates many concurrent UEs / sessions               |
| Valid MD5 authenticators       | Your RADIUS server will actually process them          |
| Field Engine randomization     | Every packet looks unique (IPv6 suffix + UDP sport)    |
| Realistic session lifecycle    | Proper Interim-Update and Stop packets with counters   |
| Two modes (TRex + UDP-direct)  | Works both on bare-metal TRex and inside Kubernetes    |

---

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        radload.py (single file)                      │
├─────────────────────────────────────────────────────────────────────┤
│  PacketProfile dataclass + BUILTIN_PCAP_PROFILE                      │
│  build_attr() / build_vsa() / generate_*() helpers                   │
│  build_radius_accounting_request()  ← Core packet factory            │
├───────────────────────────────┬─────────────────────────────────────┤
│   TRex STL Mode               │   UDP-Direct Mode (--udp-direct)    │
│   (run_radius_load_test)      │   (run_udp_direct_load_test)        │
│                               │                                     │
│ • STLClient + STLStream       │ • Pure Python socket.sendto()       │
│ • get_radius_streams()        │ • Maintains active_sessions[] pool  │
│ • Field Engine (STLScVmRaw)   │ • Simulates real session lifecycle  │
│ • Hardware checksum offload   │ • Good for minikube / k8s pods      │
│ • Line-rate capable           │ • Lower performance (Python)        │
└───────────────────────────────┴─────────────────────────────────────┘
```

---

## 3. Core Components Explained

### 3.1 Constants & PCAP Profile (Lines ~40-80)

All magic values come from the real capture `atp-42_23062022.pcap`:

```python
VENDOR_3GPP = 0x000028AF
SGSN_MCC_MNC = "405861"
GGSN_MCC_MNC = "405874"
RAT_MCC_MNC  = "405864"
NAS_IPV6_HEX = "240502000350eeee0010197600000001"
FRAMED_INTERFACE_ID = bytes.fromhex("000000002c4a9802")
FRAMED_IPV6_PREFIX  = bytes.fromhex("004024050203500375c6")
```

These are injected into every packet so the receiving RADIUS server sees traffic that looks like it came from a real Jio PGW.

The `BUILTIN_PCAP_PROFILE` dictionary allows easy override via a JSON file if you ever capture new traffic.

### 3.2 Packet Building Functions

#### `build_attr(attr_type, value)` & `build_vsa(vendor_id, vsa_type, value)`

Standard RADIUS attribute and Vendor-Specific Attribute (VSA) encoders. They correctly calculate lengths and wrap 3GPP VSAs inside Attribute 26.

#### `build_radius_accounting_request(...)` — The Heart of the Script

This function constructs a **complete, valid RADIUS Accounting-Request** (Code=4):

1. **Standard Attributes** (1, 6, 7, 8, 30, 31, 32, 40, 44, 45, 46, 47, 48, 49, 52, 53, 55, 61, 85, 95, 96, 97)
2. **3GPP VSAs** (Vendor 10415 / 0x000028AF):
   - VSA 1 (IMSI)
   - VSA 2, 3, 5, 8, 9, 10, 12, 13, 15, 16, 18, 21, 22, 23
3. **Correct MD5 Authenticator** calculation (the only way a real RADIUS server will accept the packet)

It intelligently includes:
- `Framed-Interface-Id` (96) + `Framed-IPv6-Prefix` (97) only when `include_dual_stack=True`
- Usage counters only for Interim/Stop packets
- Proper `Acct-Session-Time`, `Acct-Input/Output-Octets/Packets`

### 3.3 Stream Generation — `get_radius_streams()`

This is where the magic for **high-scale realistic traffic** happens.

For each of the 9 stream types (3 APNs × Start/Interim/Stop):

```python
for rid in range(256):           # 256 unique RADIUS Identifiers
    sess_data = session_pools[apn][rid]
    payload = build_radius_accounting_request(..., identifier=rid, ...)
    pkt = base_pkt / Raw(load=payload)
    streams.append(STLStream(
        packet=STLPktBuilder(pkt=pkt, vm=vm),  # <-- Field Engine here
        mode=STLTXCont(pps=pps_per_stream / 256),
        ...
    ))
```

**Field Engine (`STLScVmRaw`)** does hardware-accelerated per-packet modification:

- `src_suffix` → increments IPv6 source address suffix (makes every packet look like a different UE)
- `sport` → random UDP source port (1025–65000)
- Hardware checksum fix (`STL FixChecksumHw`)

This is **critical** — without it you would be sending 256 identical packets in a loop, which any smart RADIUS implementation would treat as duplicates or a single session.

### 3.4 Two Runtime Modes

#### Mode A: TRex STL (Default — High Performance)

```bash
python3 radload.py --pps 500 --duration 300
```

- Requires a running TRex server (`t-rex-64`)
- Uses the official TRex Python API (`STLClient`)
- Achieves true line-rate (multi-gigabit) because packet building + Field Engine runs on the NIC’s FPGA/ASIC
- Excellent flow stats per `pg_id` (you can see Start/Interim/Stop breakdown)

#### Mode B: UDP-Direct (`--udp-direct`)

Designed for running **inside a Kubernetes pod / minikube** where you cannot run TRex server.

Key intelligence in `run_udp_direct_load_test()`:

```python
active_sessions = []          # Pool of currently "live" sessions

while True:
    # 1. Check if any existing session needs an Interim or Stop
    for s in active_sessions:
        if now - s["last_packet_time"] >= interim_interval:
            if s["interim_count"] < max_interims:
                send Interim-Update (status_type=3)
            else:
                send Stop (status_type=2)
                remove from pool

    # 2. If nothing was due, start brand new sessions to keep rate
    if not packet_sent:
        create new session → send Start (status_type=1)
        add to active_sessions
```

This produces a **much more realistic traffic mix** than simply sending random Start/Interim/Stop packets. Sessions have proper lifetimes, counters grow realistically, and you see the natural Start:Interim:Stop ratio that production traffic exhibits.

---

## 4. Key Design Decisions & Production Realism

| Decision                        | Rationale                                                                 |
|--------------------------------|---------------------------------------------------------------------------|
| 256 identifiers per stream     | RADIUS Identifier is 8-bit. Real clients use the full range before reuse. |
| Separate pg_id per stream type | Allows per-APN / per-status-type statistics in TRex                      |
| Weighted stream selection      | `STREAM_WEIGHTS = [11,11,11,...12]` gives slightly more Stop packets     |
| Session pool pre-generation    | Avoids generating IMSI/session_id on every packet (performance)          |
| Built-in PCAP profile          | Zero external dependencies — script works out of the box                 |
| `--udp-direct` mode            | Makes the same script usable in CI/CD pipelines and Kubernetes clusters  |
| Hardware checksum offload      | TRex can do millions of PPS because checksums are not calculated in CPU  |

---

## 5. Command Line Usage

### On a machine with TRex server running

```bash
# Terminal 1 (TRex server)
sudo /opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml

# Terminal 2 (load generator)
cd /opt/trex/v3.06
python3 radload.py --pps 500 --duration 300
```

### Useful overrides

```bash
# Different target
python3 radload.py --target 2405:200:5f02:a392:cafe::7 --pps 1000

# Custom profile (if you captured new traffic)
python3 radload.py --profile-file /tmp/new_capture_profile.json

# Run without VLAN tag (for some lab setups)
python3 radload.py --no-vlan

# IPv4 mode (useful in some minikube / kind clusters)
python3 radload.py --ipv4 --udp-direct

# Kubernetes / minikube friendly mode (no TRex server needed)
python3 radload.py --udp-direct --pps 200 --duration 600 --interim-interval 5
```

### All CLI arguments

| Flag                    | Default                        | Purpose                                      |
|-------------------------|--------------------------------|----------------------------------------------|
| `--server` / `-s`       | `127.0.0.1`                    | TRex daemon address                          |
| `--target` / `-t`       | `2405:200:5f02:a392:cafe::7`   | RADIUS server IPv6 (or IPv4)                 |
| `--pps` / `-r`          | `500`                          | Desired packets per second                   |
| `--duration` / `-d`     | `300`                          | Test duration in seconds                     |
| `--secret`              | `testing123`                   | RADIUS shared secret                         |
| `--udp-direct`          | `False`                        | Use pure Python UDP (no TRex)                |
| `--interim-interval`    | `2`                            | Seconds between Interim-Updates (UDP mode)   |
| `--profile-file`        | (built-in)                     | Override with external JSON profile          |
| `--no-vlan`             | `False`                        | Omit 802.1Q tag                              |
| `--ipv4`                | `False`                        | Use IPv4 L3 instead of IPv6                  |

---

## 6. Understanding the Output

### TRex Mode (beautiful live stats)

```
Time   │   TX PPS │   RX PPS │    TX Total │    RX Total │ Drop%
────────────────────────────────────────────────────────────────
   2s  │      500 │        0 │         1000 │           0 │ 100.0%
  10s  │      500 │        0 │         5000 │           0 │ 100.0%
...
FINAL RESULTS
 Duration       : 300.1s
 TX Packets     : 150050
 RX Packets     : 0
 Avg TX PPS     : 500
 Packet Loss    : 100.00%   ← Expected! Responses go to kernel bond
```

The 100% "loss" is **normal** because the replies from the RADIUS server are delivered to the kernel’s networking stack, not back to TRex’s DPDK ports.

### UDP-Direct Mode

```
     0s │ sent=1 active=1
     4s │ sent=801 active=47
    10s │ sent=2001 active=38
...
[✓] UDP-direct complete: 120034 packets in 300.0s (avg 400 PPS)
```

Here you see the **active session count** fluctuating — this is the realistic behavior you want to test against your proxy.

---

## 7. How to Customize

### Option 1: Edit the script constants (quick & dirty)

Change `DEFAULT_STREAMS`, `STREAM_WEIGHTS`, MCC-MNC values, etc. directly in the file.

### Option 2: Use `--profile-file`

Create a JSON file:

```json
{
  "imsi_prefix": "91984512",
  "sample_packets": [{
    "nas_ipv6_hex": "240502000350eeee0010197600000001",
    "nas_identifier": "PGW-INDRA",
    "framed_interface_id_hex": "000000002c4a9802",
    "framed_ipv6_prefix_hex": "004024050203500375c6",
    "vsa_8": "405861",
    "vsa_9": "405874",
    "vsa_18": "405864"
  }]
}
```

Then run:

```bash
python3 radload.py --profile-file my_profile.json
```

The `apply_profile_data()` function will override the built-in values.

### Option 3: Add new APNs / stream types

Simply extend the `DEFAULT_STREAMS` list and adjust `STREAM_WEIGHTS` accordingly. The rest of the code is dynamic.

---

## 8. When to Use Which Mode?

| Environment                    | Recommended Mode     | Reason                                              |
|--------------------------------|----------------------|-----------------------------------------------------|
| Bare-metal TRex server         | TRex STL (default)   | Highest performance, hardware Field Engine          |
| Kubernetes / minikube pod      | `--udp-direct`       | No need to run TRex server inside the pod           |
| CI/CD pipeline                 | `--udp-direct`       | Simple, no external dependencies                    |
| Long duration soak test        | TRex STL             | Can run for hours at 10k+ PPS with almost no CPU    |
| Functional / correctness test  | `--udp-direct`       | Easier to debug, full session lifecycle visible     |
| Maximum realism (session mgmt) | `--udp-direct`       | The active_sessions logic is more production-like   |

---

## 9. Summary — What Makes This Script Special

1. **Single file deploy** — Copy `radload.py` into `/opt/trex/v3.06/` and it just works.
2. **Production packet fidelity** — Every attribute, VSA, and length matches real PGW traffic.
3. **Dual-stack + 3GPP correctness** — Tests the exact code paths your proxy needs for Jio IoT.
4. **256-identifier realism** — Proper RADIUS client behavior.
5. **Field Engine randomization** — Every packet is unique at the network level.
6. **Two execution modes** — Same script works in both high-performance lab and Kubernetes environments.
7. **Session lifecycle intelligence** (UDP mode) — Not just random packets; real Start/Interim/Stop flows with growing counters.

This script is purpose-built for validating a **carrier-grade, Kubernetes-native RADIUS Accounting Proxy** handling ≥500 TPS with full 3GPP attribute support.

---

**Author note for future maintainers:**  
If you ever need to add new APNs, change the interim ratio, or support RADIUS Authentication-Request as well, the structure is intentionally modular. The `build_radius_accounting_request()` function is the single source of truth for packet content.

Happy load testing! 🚀
```

I have created a comprehensive Markdown explanation file. Now, I should verify it was written correctly and perhaps show the user its location.