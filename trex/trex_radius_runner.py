#!/usr/bin/env python3
"""
══════════════════════════════════════════════════════════════════
TRex RADIUS 500 TPS Load Test Runner (Standalone)
══════════════════════════════════════════════════════════════════

Generates production-realistic RADIUS Accounting-Request traffic
with diverse IMSIs, session IDs, and Called-Station-Ids that exercise
the FreeRADIUS proxy routing logic:

  Called-Station-Id = "OLA.Electric"  → ENTERPRISE1 realm
  Called-Station-Id = "Ather.Motors"  → ENTERPRISE2 realm

Each stream carries unique per-packet data (IMSI, session, IP) while
the TRex Field Engine adds further per-packet randomization of
source IPv6 suffix and UDP source port.

Usage:
  python3 trex_radius_runner.py --duration 300 --pps 500
══════════════════════════════════════════════════════════════════
"""

import argparse
import hashlib
import os
import random
import struct
import sys
import time

# ─── TRex client library auto-detect ────────────────────────────
_trex_paths = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 'automation', 'trex_control_plane', 'interactive'),
    '/opt/trex/v3.06/automation/trex_control_plane/interactive',
    '/opt/trex/automation/trex_control_plane/interactive',
]
for _p in _trex_paths:
    if os.path.isdir(_p):
        sys.path.insert(0, _p)
        break
else:
    print("[!] TRex client library not found. Searched:")
    for _p in _trex_paths:
        print(f"    {_p}")
    print("[!] Run from the TRex directory:")
    print("    cd /opt/trex/v3.06 && python3 trex_radius_runner.py")
    sys.exit(1)

from trex.stl.api import *
from scapy.all import Dot1Q


# ══════════════════════════════════════════════════════════════════
# RADIUS Packet Builders
# ══════════════════════════════════════════════════════════════════

def build_attr(attr_type, value):
    """Build a RADIUS TLV attribute: Type(1B) | Length(1B) | Value(NB)."""
    if isinstance(value, str):
        value = value.encode()
    return struct.pack("BB", attr_type, 2 + len(value)) + value


def build_vsa(vendor_id, vsa_type, vsa_value):
    """Build a Vendor-Specific Attribute per RFC 2865 §5.26."""
    if isinstance(vsa_value, str):
        vsa_value = vsa_value.encode()
    vsa_sub = struct.pack("BB", vsa_type, 2 + len(vsa_value)) + vsa_value
    outer_len = 2 + 4 + len(vsa_sub)
    return struct.pack("BB", 26, outer_len) + struct.pack("!I", vendor_id) + vsa_sub


def generate_imsi():
    """Generate a realistic 15-digit IMSI (MCC=405, MNC=874 from production PCAP)."""
    suffix = random.randint(10000000, 99999999)
    return f"9157530{suffix:08d}"


def generate_session_id(prefix="240502000310EEEE00103331"):
    """Generate a unique session ID matching production format."""
    suffix = os.urandom(5).hex().upper()
    return f"{prefix}{suffix}"


def generate_framed_ip():
    """Generate a random Framed-IP-Address (10.x.x.x private range)."""
    return struct.pack("!I", (10 << 24) | random.randint(0, 0xFFFFFF))


def build_radius_accounting_request(
    called_station,
    acct_status_type,
    shared_secret,
    identifier=0x42,
):
    """
    Build a complete RADIUS Accounting-Request (Code=4) with unique
    per-packet fields: IMSI, User-Name, Session-Id, Framed-IP.

    The Authenticator is computed per RFC 2866:
        MD5(Code + ID + Length + 16_zeros + Attributes + SharedSecret)
    """
    if isinstance(shared_secret, str):
        shared_secret = shared_secret.encode()
    if isinstance(called_station, str):
        called_station = called_station.encode()

    # Generate unique per-packet data
    imsi = generate_imsi()
    user_name = f"{imsi}@{called_station.decode()}".encode()
    calling_station = imsi.encode()
    session_id = generate_session_id().encode()
    framed_ip = generate_framed_ip()

    # ── Attributes (matching production PCAP structure) ──────────
    attrs = bytearray()

    # Standard RADIUS attributes
    attrs += build_attr(1, user_name)                                # User-Name (IMSI@APN)
    attrs += build_attr(95, bytes.fromhex(                           # NAS-IPv6-Address
                        "240502000310eeee0010197600000c01"))
    attrs += build_attr(32, b"PGW")                                  # NAS-Identifier
    attrs += build_attr(6, struct.pack("!I", 2))                     # Service-Type = Framed
    attrs += build_attr(7, struct.pack("!I", 7))                     # Framed-Protocol = GPRS
    attrs += build_attr(8, framed_ip)                                # Framed-IP-Address (random)
    attrs += build_attr(30, called_station)                          # Called-Station-Id (APN)
    attrs += build_attr(31, calling_station)                         # Calling-Station-Id (IMSI)
    attrs += build_attr(40, struct.pack("!I", acct_status_type))     # Acct-Status-Type

    if acct_status_type == 2:  # Stop records include counters
        attrs += build_attr(42, struct.pack("!I", random.randint(0, 100000)))  # Input-Octets
        attrs += build_attr(43, struct.pack("!I", random.randint(0, 100000)))  # Output-Octets

    attrs += build_attr(44, session_id)                              # Acct-Session-Id (unique)
    attrs += build_attr(45, struct.pack("!I", 2))                    # Acct-Authentic = Local

    if acct_status_type == 2:  # Stop
        attrs += build_attr(46, struct.pack("!I", random.randint(0, 3600)))  # Session-Time
        attrs += build_attr(49, struct.pack("!I", 1))                # Terminate-Cause = User-Request

    attrs += build_attr(61, struct.pack("!I", 18))                   # NAS-Port-Type = Wireless
    attrs += build_attr(52, struct.pack("!I", 0))                    # Acct-Input-Gigawords
    attrs += build_attr(53, struct.pack("!I", 0))                    # Acct-Output-Gigawords
    attrs += build_attr(55, struct.pack("!I", int(time.time())))     # Event-Timestamp (now)

    # Vendor-Specific Attributes (3GPP, Vendor 0x000028AF)
    V = 0x000028AF
    attrs += build_vsa(V, 1, f"405874{imsi[6:]}".encode())          # 3GPP-IMSI
    attrs += build_vsa(V, 2, struct.pack("!I", random.randint(0, 0xFFFFFF)))
    attrs += build_vsa(V, 3, struct.pack("!I", 0))
    attrs += build_vsa(V, 5, b"08-009000CCC_VF_GPRS_PRE")
    attrs += build_vsa(V, 8, b"405874")
    attrs += build_vsa(V, 9, b"405873")
    attrs += build_vsa(V, 10, b"5")
    attrs += build_vsa(V, 12, b"0")
    attrs += build_vsa(V, 13, b"0000")
    attrs += build_vsa(V, 15, bytes.fromhex("240502000310eeee001033310000"))
    attrs += build_vsa(V, 16, bytes.fromhex("240502000350eeee001033310000"))
    attrs += build_vsa(V, 18, b"405874")
    attrs += build_vsa(V, 21, struct.pack("!B", 6))
    attrs += build_vsa(V, 22, bytes.fromhex("82044578002a0445780011ab23"))
    attrs += build_vsa(V, 23, struct.pack("!H", 0x2200))

    # ── RFC 2866 Authenticator ──────────────────────────────────
    code = 4  # Accounting-Request
    radius_length = 20 + len(attrs)
    zero_auth = b'\x00' * 16
    header = struct.pack("!BBH", code, identifier, radius_length)
    authenticator = hashlib.md5(
        header + zero_auth + bytes(attrs) + shared_secret
    ).digest()

    return header + authenticator + bytes(attrs)


# ══════════════════════════════════════════════════════════════════
# TRex Stream Generation
# ══════════════════════════════════════════════════════════════════

# Byte offsets for Ether(14) / Dot1Q(4) / IPv6(40) / UDP(8) / RADIUS
OFF_IPV6     = 18          # IPv6 header start
OFF_UDP      = 58          # UDP header start
OFF_IPV6_SRC = 26 + 12     # Last 4 bytes of IPv6 src (offset 38)
OFF_UDP_SPORT = 58         # UDP source port (2 bytes)


def get_radius_streams(target_ip, src_ip, src_mac, dst_mac,
                       vlan_id, pps_total, shared_secret):
    """
    Build 4 streams (OLA Start/Stop + Ather Start/Stop) with unique
    RADIUS payloads per stream. Each stream has a different IMSI, session
    ID, and Called-Station-Id to exercise FreeRADIUS proxy routing.

    Stream distribution (matching production PCAP ratios):
      Stream 1: OLA.Electric   Start  (25% of PPS)
      Stream 2: OLA.Electric   Stop   (25% of PPS)
      Stream 3: Ather.Motors   Start  (25% of PPS)
      Stream 4: Ather.Motors   Stop   (25% of PPS)
    """

    # Build 4 unique RADIUS payloads with different APNs and status types
    stream_configs = [
        ("ola_start",   "OLA.Electric",  1, 1),
        ("ola_stop",    "OLA.Electric",  2, 2),
        ("ather_start", "Ather.Motors",  1, 3),
        ("ather_stop",  "Ather.Motors",  2, 4),
    ]

    # Base Ethernet/Dot1Q/IPv6/UDP header — shared across all streams
    # NOTE: Dot1Q is in the packet, NOT in trex_cfg.yaml (avoids double-tagging)
    base_pkt = (
        Ether(src=src_mac, dst=dst_mac) /
        Dot1Q(vlan=vlan_id) /
        IPv6(src=src_ip, dst=target_ip) /
        UDP(sport=1025, dport=1813)
    )

    # Field Engine: randomize src IPv6 + src port per-packet
    # NOTE: RADIUS Identifier is varied via 256 pre-built packets per stream
    # (each with a valid MD5 Authenticator), NOT via the field engine.
    vm = STLScVmRaw([
        # Cycle IPv6 src suffix through 500 unique client addresses
        STLVmFlowVar(name="src_suffix", min_value=1, max_value=500,
                     size=4, op="inc"),
        STLVmWrFlowVar(fv_name="src_suffix", pkt_offset=OFF_IPV6_SRC),

        # Cycle UDP source port through a small range (1025-1032)
        # Randomizing 64k ports creates too many APISIX UDP sessions and exhausts ephemeral ports
        STLVmFlowVar(name="sport", min_value=1025, max_value=1032,
                     size=2, op="inc"),
        STLVmWrFlowVar(fv_name="sport", pkt_offset=OFF_UDP_SPORT),

        # Hardware UDP checksum fix (mandatory for IPv6)
        STLVmFixChecksumHw(l3_offset=OFF_IPV6, l4_offset=OFF_UDP,
                           l4_type=CTRexVmInsFixHwCs.L4_TYPE_UDP),
    ])

    pps_per_stream = pps_total / len(stream_configs)
    streams = []

    for name, apn, status_type, pg_id in stream_configs:
        # Build 256 packets with different RADIUS IDs (0-255),
        # each with a valid MD5 Authenticator. This prevents
        # FreeRADIUS "conflicting packet" errors caused by all
        # packets having the same ID (was hardcoded 0x42/66).
        for rid in range(256):
            payload = build_radius_accounting_request(
                called_station=apn,
                acct_status_type=status_type,
                shared_secret=shared_secret,
                identifier=rid,
            )
            pkt = base_pkt / Raw(load=payload)

            stream = STLStream(
                name=f"{name}_id{rid}",
                packet=STLPktBuilder(pkt=pkt, vm=vm),
                mode=STLTXCont(pps=pps_per_stream / 256),
                flow_stats=STLFlowStats(pg_id=pg_id) if rid == 0 else None,
            )
            streams.append(stream)

        # Log what was generated
        pkt_len = len(pkt)
        print(f"    [{name:14s}]  APN={apn:14s}  "
              f"{'Start' if status_type==1 else 'Stop ':5s}  "
              f"pg_id={pg_id}  {pps_per_stream:.0f} PPS  {pkt_len}B")

    return streams


# ══════════════════════════════════════════════════════════════════
# Runner
# ══════════════════════════════════════════════════════════════════

def run_radius_load_test(args):
    """Execute the RADIUS load test using dynamically built streams."""
    client = STLClient(server=args.server)

    try:
        print(f"\n[*] Connecting to TRex server at {args.server}...")
        client.connect()
        print(f"[✓] Connected")

        client.reset(ports=[args.port])
        print(f"[✓] Port {args.port} acquired and reset")

        print(f"[*] Generating streams with unique RADIUS payloads...")
        streams = get_radius_streams(
            target_ip=args.target,
            src_ip=args.src_ip,
            src_mac=args.src_mac,
            dst_mac=args.dst_mac,
            vlan_id=args.vlan,
            pps_total=args.pps,
            shared_secret=args.secret.encode(),
        )

        client.remove_all_streams(ports=[args.port])
        client.add_streams(streams, ports=[args.port])
        print(f"[✓] {len(streams)} streams loaded\n")

        print(f"[*] Sending to [{args.target}]:1813 via {args.dst_mac}")
        print(f"[*] Starting {args.pps} PPS for {args.duration}s...\n")

        client.start(
            ports=[args.port],
            mult=f"{args.pps}pps",
            duration=args.duration,
            force=True,
        )
        print(f"[✓] Traffic started!\n")

        # ── Live monitoring ──────────────────────────────────────
        hdr = (f"{'Time':>7s} │ {'TX PPS':>9s} │ {'RX PPS':>9s} │ "
               f"{'TX Total':>11s} │ {'RX Total':>11s} │ {'Drop%':>6s}")
        sep = "─" * len(hdr)
        print(sep)
        print(hdr)
        print(sep)

        t0 = time.time()
        while client.is_traffic_active():
            time.sleep(2)
            s = client.get_stats().get(args.port, {})
            tx = s.get('opackets', 0)
            rx = s.get('ipackets', 0)
            dp = (tx - rx) / tx * 100 if tx else 0
            el = time.time() - t0
            print(f"{el:6.0f}s │ {s.get('tx_pps',0):9.0f} │ "
                  f"{s.get('rx_pps',0):9.0f} │ {tx:11,d} │ "
                  f"{rx:11,d} │ {dp:5.1f}%")

        # ── Final results ────────────────────────────────────────
        fs = client.get_stats()
        p = fs.get(args.port, {})
        dur = time.time() - t0
        ttx = p.get('opackets', 0)
        trx = p.get('ipackets', 0)

        print(f"\n{'═' * 60}")
        print("  FINAL RESULTS")
        print(f"{'═' * 60}")
        print(f"  Duration       : {dur:.1f}s")
        print(f"  TX Packets     : {ttx:,d}")
        print(f"  RX Packets     : {trx:,d}")
        print(f"  Avg TX PPS     : {ttx/dur:.0f}" if dur else "")
        print(f"  TX Bytes       : {p.get('obytes', 0):,d}")
        print(f"  RX Bytes       : {p.get('ibytes', 0):,d}")
        if ttx:
            print(f"  Packet Loss    : {(ttx-trx)/ttx*100:.2f}%")
            print(f"  (NOTE: Loss is expected — RADIUS responses go to")
            print(f"   kernel bond0.392, not back to TRex DPDK port)")

        names = {1: "OLA-Start", 2: "OLA-Stop", 3: "Ather-Start", 4: "Ather-Stop"}
        print()
        for pg_id, name in names.items():
            pg_data = fs.get('flow_stats', {}).get(pg_id)
            if pg_data:
                stx = sum(pg_data.get('tx_pkts', {}).values())
                srx = sum(pg_data.get('rx_pkts', {}).values())
                print(f"  {name:14s} : TX={stx:>8,d}  RX={srx:>8,d}")

        print(f"\n[✓] Test complete!")
        return 0

    except STLError as e:
        print(f"\n[✗] TRex Error: {e}")
        return 1
    except KeyboardInterrupt:
        print("\n[!] Interrupted — stopping traffic...")
        client.stop(ports=[args.port])
        return 2
    finally:
        client.disconnect()
        print("[*] Disconnected from TRex")


# ══════════════════════════════════════════════════════════════════
# Entry Point
# ══════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="RADIUS 500 TPS Load Test via TRex (Standalone)",
    )
    parser.add_argument("--server", "-s", default="127.0.0.1",
                        help="TRex server IP (default: 127.0.0.1)")
    parser.add_argument("--target", "-t", default="2405:200:5f02:a392:cafe::7",
                        help="FreeRADIUS / APISIX target IPv6")
    parser.add_argument("--src-ip", default="2405:200:5f02:b392:200::33",
                        help="TRex source IPv6 (bond0.392)")
    parser.add_argument("--src-mac", default="88:e9:a4:59:8b:e4",
                        help="TRex port 0 MAC (ConnectX-6 ens4f0np0)")
    parser.add_argument("--dst-mac", default="00:22:bd:f8:19:ff",
                        help="Gateway/router MAC (next-hop)")
    parser.add_argument("--vlan", type=int, default=392,
                        help="802.1Q VLAN ID (default: 392)")
    parser.add_argument("--secret", default="testing123",
                        help="RADIUS shared secret (clients.conf)")
    parser.add_argument("--pps", "-r", type=int, default=500,
                        help="Total PPS across all streams (default: 500)")
    parser.add_argument("--duration", "-d", type=int, default=300,
                        help="Test duration in seconds (default: 300)")
    parser.add_argument("--port", "-p", type=int, default=0,
                        help="TRex NIC port index (default: 0)")

    args = parser.parse_args()

    print("╔═══════════════════════════════════════════════════════╗")
    print("║    RADIUS 500 TPS Load Test — TRex Generator         ║")
    print("╚═══════════════════════════════════════════════════════╝")
    print(f"  Target     : [{args.target}]:1813")
    print(f"  Src IPv6   : {args.src_ip}")
    print(f"  Src MAC    : {args.src_mac}")
    print(f"  Dst MAC    : {args.dst_mac}  (gateway)")
    print(f"  VLAN       : {args.vlan}")
    print(f"  Secret     : {'*' * len(args.secret)}")
    print(f"  Rate       : {args.pps} PPS  ({args.pps//4} per stream × 4)")
    print(f"  Duration   : {args.duration}s")

    sys.exit(run_radius_load_test(args))


if __name__ == "__main__":
    main()
