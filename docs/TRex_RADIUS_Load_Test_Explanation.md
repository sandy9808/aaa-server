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
| Phased session lifecycle       | Sequential Start → Interim → Stop phases               |
| Full 3GPP VSA suite            | IMSI, IMEI, SGSN addr, User-Location, MS-Timezone, Secondary-RAT |

---

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        radload.py (single file)                      │
├─────────────────────────────────────────────────────────────────────┤
│  Constants from atp-42_23062022.pcap                                 │
│  build_attr() / build_vsa() / generate_*() helpers                   │
│  build_radius_accounting_request()  ← Core packet factory            │
├─────────────────────────────────────────────────────────────────────┤
│   TRex STL Mode (run_radius_load_test)                               │
│                                                                      │
│ • STLClient + STLStream                                              │
│ • get_radius_streams() → stream_groups (start/interim/stop)          │
│ • Phased execution: Start → Interim → Stop (duration/3 each)        │
│ • Field Engine (STLScVmRaw) for per-packet randomization             │
│ • Hardware checksum offload                                          │
│ • Line-rate capable                                                  │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 3. Core Components Explained

### 3.1 Constants & PCAP-Derived Values (Lines ~66-104)

All magic values come from the real capture `atp-42_23062022.pcap`:

```python
VENDOR_3GPP = 0x000028AF
SGSN_MCC_MNC = "405861"
GGSN_MCC_MNC = "405874"
RAT_MCC_MNC  = "405864"
IMSI_MCC_MNC = "405874"
NAS_IPV6_HEX = "240502000350eeee0010197600000001"
FRAMED_INTERFACE_ID = bytes.fromhex("000000002c4a9802")
FRAMED_IPV6_PREFIX  = bytes.fromhex("004024050203500375c6")
VSA_USER_LOCATION   = bytes.fromhex("240502000310eeee0010333100000001")
VSA_MS_TIMEZONE     = bytes.fromhex("240502000350eeee0010333100000001")
VSA_SECONDARY_RAT   = bytes.fromhex("82044578002a0445780011ab23")
```

These are injected into every packet so the receiving RADIUS server sees traffic that looks like it came from a real Jio PGW.

Additional constants control identity generation:

```python
IMSI_PREFIX    = "91575325"        # First 8 digits of generated IMSIs
NAS_IDENTIFIER = "PGW"            # NAS-Identifier attribute (32)
GPRS_QOS       = b"08-009000CCC_VF_GPRS_PRE"   # 3GPP-GPRS-QoS-Profile (VSA 5)
```

### 3.2 Identity Generator Functions

| Function               | Output                        | Example                        |
|------------------------|-------------------------------|--------------------------------|
| `generate_imsi()`      | 15-digit IMSI                 | `915753251234567`              |
| `generate_session_id()`| Hex session ID with prefix    | `240502000350EEEE0010333112AB` |
| `generate_framed_ip()` | 4-byte IPv4 in `10.x.x.x`    | `10.42.17.200`                 |
| `generate_msisdn()`    | 12-digit MSISDN               | `919812345678`                 |
| `generate_imei()`      | 15-digit IMEI                 | `351234567890123`              |
| `generate_sgsn_addr()` | IPv4 string in `10.20.x.x`   | `10.20.42.17`                  |

These are called during session pool pre-generation so every RADIUS Identifier gets unique identity data.

### 3.3 Packet Building Functions

#### `build_attr(attr_type, value)` & `build_vsa(vendor_id, vsa_type, value)`

Standard RADIUS attribute and Vendor-Specific Attribute (VSA) encoders. They correctly calculate lengths and wrap 3GPP VSAs inside Attribute 26.

#### `build_radius_accounting_request(...)` — The Heart of the Script

This function constructs a **complete, valid RADIUS Accounting-Request** (Code=4):

1. **Standard Attributes**:
   - 1 (User-Name), 6 (Service-Type), 7 (Framed-Protocol), 8 (Framed-IP-Address)
   - 30 (Called-Station-Id), 31 (Calling-Station-Id), 32 (NAS-Identifier)
   - 40 (Acct-Status-Type), 44 (Acct-Session-Id), 45 (Acct-Authentic)
   - 52 (Acct-Input-Gigawords), 53 (Acct-Output-Gigawords), 55 (Event-Timestamp)
   - 61 (NAS-Port-Type), 85 (Acct-Interim-Interval), 95 (NAS-IPv6-Address)
   - 96 (Framed-Interface-Id), 97 (Framed-IPv6-Prefix)
   - For Interim/Stop only: 42 (Acct-Input-Octets), 43 (Acct-Output-Octets), 46 (Acct-Session-Time), 47 (Acct-Input-Packets), 48 (Acct-Output-Packets)
   - For Stop only: 49 (Acct-Terminate-Cause)

2. **3GPP VSAs** (Vendor 10415 / 0x000028AF):
   - VSA 1 (IMSI), VSA 2 (Charging-ID), VSA 3 (PDP-Type)
   - VSA 5 (GPRS-QoS-Profile), VSA 6 (SGSN-Address)
   - VSA 8 (SGSN-MCC-MNC), VSA 9 (GGSN-MCC-MNC), VSA 10 (NSAPI)
   - VSA 12 (Selection-Mode), VSA 13 (Charging-Characteristics)
   - VSA 15 (User-Location-Info), VSA 16 (MS-TimeZone)
   - VSA 18 (RAT-Type-MCC-MNC), VSA 20 (IMEISV)
   - VSA 21 (RAT-Type), VSA 22 (Secondary-RAT-Usage)
   - VSA 23 (UE-Usage-Type)

3. **Correct MD5 Authenticator** calculation (the only way a real RADIUS server will accept the packet)

It intelligently includes:
- `Framed-Interface-Id` (96) + `Framed-IPv6-Prefix` (97) in **all** packets (always dual-stack)
- Usage counters (octets, packets, session-time) only for Interim/Stop packets
- `Acct-Interim-Interval` (85) in **all** packet types (Start, Interim, Stop)
- `Acct-Terminate-Cause` (49) only in Stop packets

### 3.4 Stream Generation — `get_radius_streams()`

This is where the magic for **high-scale realistic traffic** happens.

Streams are organized into **three groups** (`start`, `interim`, `stop`) for phased execution:

```python
stream_groups = {"start": [], "interim": [], "stop": []}

for idx, (name, apn, status_type, pg_id) in enumerate(stream_configs):
    for rid in range(256):           # 256 unique RADIUS Identifiers
        sess_data = session_pools[apn][rid]
        payload = build_radius_accounting_request(..., identifier=rid, ...)
        pkt = base_pkt / Raw(load=payload)
        stream_groups[status_name.lower()].append(STLStream(
            packet=STLPktBuilder(pkt=pkt, vm=vm),
            mode=STLTXCont(pps=pps_per_stream / 256),
            flow_stats=STLFlowStats(pg_id=pg_id) if rid == 0 else None,
        ))
```

**Field Engine (`STLScVmRaw`)** does hardware-accelerated per-packet modification:

- `src_suffix` → increments IPv6 source address suffix (1–500, makes every packet look like a different UE)
- `sport` → random UDP source port (1025–65000)
- Hardware checksum fix (`STLVmFixChecksumHw`)

This is **critical** — without it you would be sending 256 identical packets in a loop, which any smart RADIUS implementation would treat as duplicates or a single session.

**IPv4 mode** uses corresponding IPv4 offsets for the Field Engine when `--ipv4` is specified.

### 3.5 Phased Execution — `run_radius_load_test()`

Unlike simple continuous sending, the script runs traffic in **three sequential phases**:

```
Total Duration (e.g. 300s)
├── Phase 1: START    (100s) — All Start packets across 3 APNs
├── Phase 2: INTERIM  (100s) — All Interim-Update packets
└── Phase 3: STOP     (100s) — All Stop packets
```

For each phase:
1. All streams from the previous phase are removed
2. The current phase's streams are loaded
3. Traffic runs at the specified PPS for `duration / 3` seconds
4. Live stats are printed every 2 seconds

This produces a **realistic session lifecycle flow** — sessions are established, receive interim updates, and are torn down in order.

---

## 4. Key Design Decisions & Production Realism

| Decision                        | Rationale                                                                 |
|--------------------------------|---------------------------------------------------------------------------|
| 256 identifiers per stream     | RADIUS Identifier is 8-bit. Real clients use the full range before reuse. |
| Separate pg_id per stream type | Allows per-APN / per-status-type statistics in TRex                      |
| Weighted stream selection      | `STREAM_WEIGHTS = [11,11,11,...12]` gives slightly more Stop packets     |
| Session pool pre-generation    | Avoids generating IMSI/session_id on every packet (performance)          |
| Flow stats on rid=0 only       | Avoids per-packet stat overhead while still tracking per-stream-type     |
| Three-phase execution          | Realistic Start→Interim→Stop lifecycle without interleaving             |
| Hardware checksum offload      | TRex can do millions of PPS because checksums are not calculated in CPU  |
| Full 3GPP VSA suite            | 16 different VSAs match real PGW traffic exactly                         |

---

## 5. Command Line Usage

### On a machine with TRex server running

```bash
# Terminal 1 (TRex server)
cp trex/trex_cfg.yaml /etc/trex_cfg_radius.yaml
sudo /opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml

# Terminal 2 (load generator)
cp trex/radload.py /opt/trex/v3.06/
cd /opt/trex/v3.06
python3 radload.py --pps 500 --duration 300
```

### Useful overrides

```bash
# Different target
python3 radload.py --target 2405:200:5f02:a392:cafe::7 --pps 1000

# Custom source addressing
python3 radload.py --src-ip 2405:200:5f02:b392:200::33 --src-mac 88:e9:a4:59:8b:e4

# Custom destination MAC (e.g., different gateway)
python3 radload.py --dst-mac 00:22:bd:f8:19:ff

# Run without VLAN tag (for some lab setups)
python3 radload.py --no-vlan

# IPv4 mode (auto-switches src-ip to 10.0.0.33 if default)
python3 radload.py --ipv4

# Use a different TRex port
python3 radload.py --port 1

# Custom VLAN ID
python3 radload.py --vlan 100
```

### All CLI arguments

| Flag                    | Default                                | Purpose                                      |
|-------------------------|----------------------------------------|----------------------------------------------|
| `--server` / `-s`       | `127.0.0.1`                            | TRex daemon address                          |
| `--target` / `-t`       | `2405:200:5f02:a392:cafe::7`           | RADIUS server IPv6 (or IPv4 with `--ipv4`)   |
| `--src-ip`              | `2405:200:5f02:b392:200::33`           | Source IP for L3 header                      |
| `--src-mac`             | `88:e9:a4:59:8b:e4`                    | Source MAC for L2 header                     |
| `--dst-mac`             | `00:22:bd:f8:19:ff`                    | Destination MAC for L2 header                |
| `--vlan`                | `392`                                  | 802.1Q VLAN ID                               |
| `--secret`              | `testing123`                           | RADIUS shared secret                         |
| `--pps` / `-r`          | `500`                                  | Desired packets per second                   |
| `--duration` / `-d`     | `300`                                  | Total test duration in seconds (split into 3 phases) |
| `--port` / `-p`         | `0`                                    | TRex port index to use                       |
| `--no-vlan`             | `False`                                | Omit 802.1Q tag                              |
| `--ipv4`                | `False`                                | Use IPv4 L3 instead of IPv6                  |

---

## 6. Understanding the Output

### Banner & Stream Summary

```
╔═══════════════════════════════════════════════════════════╗
║  RADIUS 500 TPS — PCAP-Realistic TRex Generator          ║
╚═══════════════════════════════════════════════════════════╝
  Mode       : TRex STL
  Target     : [2405:200:5f02:a392:cafe::7]:1813
  Streams    : 9 (3 APNs × Start/Interim/Stop)
  Rate       : 500 PPS
  Duration   : 300s
```

Each stream prints its configuration:

```
    [ola_start     ]  APN=OLA.Electric    Start     pg_id=1  55 PPS  342B
    [ola_interim   ]  APN=OLA.Electric    Interim   pg_id=2  55 PPS  394B
    ...
```

### Live Stats (per phase)

```
  Time │    TX PPS │    RX PPS │    TX Total │    RX Total │ Drop%
──────────────────────────────────────────────────────────────────
    2s │       500 │         0 │        1000 │           0 │ 100.0%
   10s │       500 │         0 │        5000 │           0 │ 100.0%
...
```

### Final Results

```
══════════════════════════════════════════════════════════════
  FINAL RESULTS
══════════════════════════════════════════════════════════════
  Duration       : 300.1s
  TX Packets     : 150,050
  RX Packets     : 0
  Avg TX PPS     : 500
  TX Bytes       : 51,317,100
  RX Bytes       : 0
  Packet Loss    : 100.00%
  (NOTE: RX loss expected — responses go to kernel bond0.392)

  OLA.Electric-Start    : TX=  16,500  RX=       0
  OLA.Electric-Interim  : TX=  16,500  RX=       0
  OLA.Electric-Stop     : TX=  16,500  RX=       0
  ...
```

The 100% "loss" is **normal** because the replies from the RADIUS server are delivered to the kernel's networking stack, not back to TRex's DPDK ports. Per-stream flow stats break down TX/RX by APN and status type.

---

## 7. How to Customize

### Option 1: Edit the script constants (quick & dirty)

Change `DEFAULT_STREAMS`, `STREAM_WEIGHTS`, MCC-MNC values, etc. directly in the file.

### Option 2: Add new APNs / stream types

Simply extend the `DEFAULT_STREAMS` list and adjust `STREAM_WEIGHTS` accordingly:

```python
DEFAULT_STREAMS: List[Tuple[str, str, int, int]] = [
    ("ola_start",    "OLA.Electric",  1, 1),
    ("ola_interim",  "OLA.Electric",  3, 2),
    ("ola_stop",     "OLA.Electric",  2, 3),
    # ... existing entries ...
    ("newapn_start", "NEW.APN",       1, 10),  # Add new APN
    ("newapn_interim","NEW.APN",      3, 11),
    ("newapn_stop",  "NEW.APN",       2, 12),
]
STREAM_WEIGHTS = [11, 11, 11, 11, 11, 11, 11, 11, 12, 11, 11, 11]
```

The rest of the code is dynamic — the phased execution, session pools, and stream generation will automatically adapt.

### Option 3: Change source/destination addressing

Use CLI arguments instead of editing the script:

```bash
python3 radload.py \
    --src-ip 2405:200:5f02:b392:200::99 \
    --src-mac aa:bb:cc:dd:ee:ff \
    --dst-mac 11:22:33:44:55:66 \
    --vlan 200
```

---

## 8. TRex Library Auto-Discovery

The script automatically searches for the TRex Python client library in three locations:

1. `./automation/trex_control_plane/interactive/` (relative to script)
2. `/opt/trex/v3.06/automation/trex_control_plane/interactive/`
3. `/opt/trex/automation/trex_control_plane/interactive/`

If none are found, it prints a helpful error and exits. This makes the script work both when copied into the TRex directory and when run from the repo.

---

## 9. Summary — What Makes This Script Special

1. **Single file deploy** — Copy `radload.py` into `/opt/trex/v3.06/` and it just works.
2. **Production packet fidelity** — Every attribute, VSA, and length matches real PGW traffic.
3. **Dual-stack + 3GPP correctness** — Tests the exact code paths your proxy needs for Jio IoT.
4. **Full 3GPP VSA suite** — 16 VSAs including IMEI, User-Location, MS-Timezone, and Secondary-RAT.
5. **256-identifier realism** — Proper RADIUS client behavior across the full identifier space.
6. **Field Engine randomization** — Every packet is unique at the network level (IPv6 suffix + UDP sport).
7. **Phased session lifecycle** — Sequential Start → Interim → Stop phases simulate realistic session flows.
8. **IPv4/IPv6 dual-mode** — Same script works for both IPv4 and IPv6 lab environments.
9. **Configurable L2/L3 addressing** — Source/destination MAC, IP, VLAN all configurable via CLI.

This script is purpose-built for validating a **carrier-grade, Kubernetes-native RADIUS Accounting Proxy** handling ≥500 TPS with full 3GPP attribute support.

## 10. Math & Projections for a 30-Minute Soak Test (1800s)

If you run the load test script with `--duration 1800` (30 minutes) at the default rate of `500 TPS` (packets per second), the traffic generator executes three sequential 10-minute phases (`600s` each):

### Phase 1: Start Phase (0s – 600s)
* **Active Stream:** Only the `Start` streams are active.
* **Duration:** 10 minutes (600 seconds).
* **TX Packets:** `500 PPS * 600s = 300,000` packets.
* **Database Impact:**
  * `accounting_events` table gets `300,000` raw `start` records.
  * `sessions` table creates `768` unique active sessions (`256` sessions per APN across `3` APNs). Each session maps to a unique generated subscriber ID (IMSI/MSISDN).
  * **Dashboard UI Metrics:**
    * *Total Events:* `300,000`
    * *Complete CDRs:* `0` (no sessions are closed yet)
    * *Active Sessions:* `768`
    * *Network Data Transferred:* `0 B` (Start packets contain `0` octets)

### Phase 2: Interim Phase (600s – 1200s)
* **Active Stream:** Only the `Interim` streams are active.
* **Duration:** 10 minutes (600 seconds).
* **TX Packets:** `500 PPS * 600s = 300,000` packets.
* **Octets per Packet:** `input_octets = 25,000`, `output_octets = 35,000` (Total = `60,000` bytes).
* **Database Impact:**
  * `accounting_events` gets `300,000` raw `interim` records.
  * `sessions` updates its `record_count` and stores the maximum octets per session (which is `25,000` input and `35,000` output bytes). Because of the `GREATEST()` aggregation, these fields are NOT summed per interim packet (preventing double-counting).
  * **Dashboard UI Metrics:**
    * *Total Events:* `600,000` (cumulative)
    * *Complete CDRs:* `0`
    * *Active Sessions:* `768`
    * *Network Data Transferred:* `768 sessions * 60,000 bytes = 46,080,000 bytes ≈ 43.9 MB` (total across the entire network)
    * *Per-Subscriber Utilization:* Each of the `768` unique subscribers shows `58.6 KB` total volume (`↓34.2 KB` output / `↑24.4 KB` input).

### Phase 3: Stop Phase (1200s – 1800s)
* **Active Stream:** Only the `Stop` streams are active.
* **Duration:** 10 minutes (600 seconds).
* **TX Packets:** `500 PPS * 600s = 300,000` packets.
* **Octets per Packet:** `input_octets = 50,000`, `output_octets = 70,000` (Total = `120,000` bytes).
* **Database Impact:**
  * `accounting_events` gets `300,000` raw `stop` records.
  * `sessions` sets `stop_ts`, status = `'complete'`, and updates octets to the final greatest values: `50,000` input and `70,000` output bytes.
  * **Dashboard UI Metrics (Final State):**
    * *Total Events:* `900,000`
    * *Complete CDRs:* `768` (all sessions are now complete)
    * *Active Sessions:* `0`
    * *Network Data Transferred:* `768 sessions * 120,000 bytes = 92,160,000 bytes ≈ 87.89 MB`
    * *Per-Subscriber Utilization:* Each unique subscriber will show:
      * **Utilization:** `117.2 KB` (`↓68.4 KB` output / `↑48.8 KB` input).
      * **Sessions:** `1`.
      * **Access Events:** `~1,171` events (1 Start, ~585 Interims, ~585 Stops distributed per session).

---

**Author note for future maintainers:**  
If you ever need to add new APNs, change the interim ratio, or support RADIUS Authentication-Request as well, the structure is intentionally modular. The `build_radius_accounting_request()` function is the single source of truth for packet content. The `DEFAULT_STREAMS` list and `STREAM_WEIGHTS` control the traffic mix, and the phased execution in `run_radius_load_test()` handles the lifecycle ordering.

Happy load testing! 🚀