#!/usr/bin/env python3
"""
══════════════════════════════════════════════════════════════════
TRex Automation Client: RADIUS 500 TPS Load Test Runner (Standalone)
══════════════════════════════════════════════════════════════════

Connects to TRex server, builds the RADIUS profile in-memory, 
runs the test at 500 TPS, and monitors performance in real-time.
All profile packet data (VLAN, MACs, IPs) is self-contained.

Usage:
  python3 trex_radius_runner.py \
    --server 127.0.0.1 \
    --target 2405:200:5f02:a392:cafe::7 \
    --pps 500 \
    --duration 300
══════════════════════════════════════════════════════════════════
"""

import argparse
import time
import sys
import json
import struct
import os
import hashlib

# TRex client library — auto-detect install path
_trex_paths = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'automation', 'trex_control_plane', 'interactive'),
    '/opt/trex/v3.06/automation/trex_control_plane/interactive',
    '/opt/trex/automation/trex_control_plane/interactive',
]
for _p in _trex_paths:
    if os.path.isdir(_p):
        sys.path.insert(0, _p)
        break
else:
    print(f"[!] TRex client library not found. Searched:\n    " + "\n    ".join(_trex_paths))
    print(f"[!] Run this script from the TRex directory, e.g.:")
    print(f"    cd /opt/trex/v3.06 && python3 trex_radius_runner.py")
    sys.exit(1)

from trex.stl.api import *
from scapy.all import Dot1Q


# ══════════════════════════════════════════════════════════════════
# RADIUS Packet Builders
# ══════════════════════════════════════════════════════════════════

def build_attr(attr_type, value):
    """Build a standard RADIUS attribute (Type, Length, Value)."""
    if isinstance(value, str):
        value = value.encode()
    length = 2 + len(value)
    return struct.pack("BB", attr_type, length) + value


def build_vsa(vendor_id, vsa_type, vsa_value):
    """Build a Vendor-Specific Attribute (RFC 2865 Section 5.26)."""
    if isinstance(vsa_value, str):
        vsa_value = vsa_value.encode()
    # VSA sub-attribute: type(1) + length(1) + value
    vsa_sub = struct.pack("BB", vsa_type, 2 + len(vsa_value)) + vsa_value
    # Outer: Type=26, Length, Vendor-ID(4), VSA-sub
    outer_len = 2 + 4 + len(vsa_sub)
    return struct.pack("BB", 26, outer_len) + struct.pack("!I", vendor_id) + vsa_sub


def build_radius_accounting_request(
    user_name=b"915753082327790@OLA.Electric",
    nas_id=b"PGW",
    called_station=b"OLA.Electric",
    calling_station=b"915753082327790",
    acct_status_type=1,  # 1=Start, 2=Stop
    session_id=b"240502000310EEEE001033310000000C01",
    shared_secret=b"testing123"
):
    """
    Build a raw RADIUS Accounting-Request (Code=4) payload
    matching the exact attribute structure from production PCAPs.
    """
    attrs = bytearray()

    # 1: User-Name
    attrs += build_attr(1, user_name)
    # 95: 3GPP-IMSI-MCC-MNC (vendor-specific-like, raw)
    attrs += build_attr(95, bytes.fromhex("240502000310eeee0010197600000c01"))
    # 32: NAS-Identifier
    attrs += build_attr(32, nas_id)
    # 6: Service-Type = Framed (2)
    attrs += build_attr(6, struct.pack("!I", 2))
    # 7: Framed-Protocol = GPRS-PDP-Context (7)
    attrs += build_attr(7, struct.pack("!I", 7))
    # 8: Framed-IPv6-Prefix (placeholder, attribute 97)
    attrs += build_attr(97, bytes.fromhex("0040fd000000000000000a65f8fc0000"))
    # 30: Called-Station-Id
    attrs += build_attr(30, called_station)
    # 31: Calling-Station-Id
    attrs += build_attr(31, calling_station)
    # 40: Acct-Status-Type
    attrs += build_attr(40, struct.pack("!I", acct_status_type))

    if acct_status_type == 2:  # Stop records have extra counters
        attrs += build_attr(42, struct.pack("!I", 0x00003511))
        attrs += build_attr(43, struct.pack("!I", 0x0000431b))

    # 44: Acct-Session-Id
    attrs += build_attr(44, session_id)
    # 45: Acct-Authentic = RADIUS (2)
    attrs += build_attr(45, struct.pack("!I", 2))

    if acct_status_type == 2:  # Stop
        attrs += build_attr(46, struct.pack("!I", 67))
        attrs += build_attr(49, struct.pack("!I", 1))

    # 61: NAS-Port-Type = Wireless-IEEE-802.16 (18)
    attrs += build_attr(61, struct.pack("!I", 18))
    # 52: Acct-Input-Gigawords
    attrs += build_attr(52, struct.pack("!I", 0))
    # 53: Acct-Output-Gigawords
    attrs += build_attr(53, struct.pack("!I", 0))
    # 55: Event-Timestamp
    attrs += build_attr(55, struct.pack("!I", 0x62b45fc5))

    # ── Vendor-Specific Attributes (Vendor 0x000028af) ──
    vendor_id = 0x000028af
    attrs += build_vsa(vendor_id, 1, b"405874706009970")
    attrs += build_vsa(vendor_id, 2, struct.pack("!I", 0x003f47ca))
    attrs += build_vsa(vendor_id, 3, struct.pack("!I", 0))
    attrs += build_vsa(vendor_id, 5, b"08-009000CCC_VF_GPRS_PRE")
    attrs += build_vsa(vendor_id, 8, b"405874")
    attrs += build_vsa(vendor_id, 9, b"405873")
    attrs += build_vsa(vendor_id, 10, b"5")
    attrs += build_vsa(vendor_id, 12, b"0")
    attrs += build_vsa(vendor_id, 13, b"0000")
    attrs += build_vsa(vendor_id, 15, bytes.fromhex("240502000310eeee001033310000"))
    attrs += build_vsa(vendor_id, 16, bytes.fromhex("240502000350eeee001033310000"))
    attrs += build_vsa(vendor_id, 18, b"405874")
    attrs += build_vsa(vendor_id, 21, struct.pack("!B", 6))
    attrs += build_vsa(vendor_id, 22, bytes.fromhex("82044578002a0445780011ab23"))
    attrs += build_vsa(vendor_id, 23, struct.pack("!H", 0x2200))

    # ── Build RADIUS header with proper Authenticator ──
    # RFC 2866: Accounting-Request Authenticator =
    #   MD5(Code + ID + Length + 16_zero_bytes + Attributes + SharedSecret)
    code = 4  # Accounting-Request
    identifier = 0x42
    radius_length = 20 + len(attrs)
    # Step 1: Build header with zero authenticator
    zero_auth = b'\x00' * 16
    header = struct.pack("!BBH", code, identifier, radius_length)
    # Step 2: Compute real authenticator
    authenticator = hashlib.md5(
        header + zero_auth + bytes(attrs) + shared_secret
    ).digest()
    return header + authenticator + bytes(attrs)


# ══════════════════════════════════════════════════════════════════
# TRex Stream Generation
# ══════════════════════════════════════════════════════════════════

def get_radius_streams(target_ip, src_ip, src_mac, dst_mac, vlan_id, pps_total, shared_secret=b"testing123"):
    """Generate the TRex Start/Stop streams with provided network configs."""
    
    radius_start_ola = build_radius_accounting_request(
        acct_status_type=1,
        called_station=b"OLA.Electric",
        session_id=b"240502000310EEEE001033310000000C0107E8053C",
        shared_secret=shared_secret
    )
    radius_stop_ola = build_radius_accounting_request(
        acct_status_type=2,
        called_station=b"OLA.Electric",
        session_id=b"240502000350EEEE0010333100000001003F47CA",
        shared_secret=shared_secret
    )

    radius_start_ather = build_radius_accounting_request(
        acct_status_type=1,
        called_station=b"Ather.Motors",
        session_id=b"240502000310EEEE001033310000000C0107E8053D",
        shared_secret=shared_secret
    )
    radius_stop_ather = build_radius_accounting_request(
        acct_status_type=2,
        called_station=b"Ather.Motors",
        session_id=b"240502000350EEEE0010333100000001003F47CB",
        shared_secret=shared_secret
    )

    # ── Base Packet Setup (Ethernet / Dot1Q / IPv6 / UDP) ──
    # VLAN tagging is done HERE in the packet (not in trex_cfg.yaml)
    # to ensure exactly one VLAN tag and no double-tagging.
    base_pkt = (
        Ether(src=src_mac, dst=dst_mac) /
        Dot1Q(vlan=vlan_id) /
        IPv6(src=src_ip, dst=target_ip) /
        UDP(sport=1025, dport=1813)  # sport randomized by Field Engine; dport=1813 (RADIUS Acct)
    )

    pkt_start_ola = base_pkt / Raw(load=radius_start_ola)
    pkt_stop_ola = base_pkt / Raw(load=radius_stop_ola)
    pkt_start_ather = base_pkt / Raw(load=radius_start_ather)
    pkt_stop_ather = base_pkt / Raw(load=radius_stop_ather)

    # ── Byte offset calculation for Ether/Dot1Q/IPv6/UDP/RADIUS ──
    # Ether:  14 bytes  (offset 0)
    # Dot1Q:   4 bytes  (offset 14)
    # IPv6:   40 bytes  (offset 18)  — src at +8 = offset 26 (16 bytes)
    # UDP:     8 bytes  (offset 58)  — sport at +0 = offset 58
    # RADIUS:           (offset 66)  — identifier at +1 = offset 67

    OFFSET_IPV6_SRC  = 18 + 8      # 26 — start of IPv6 src (16 bytes)
    OFFSET_UDP_SPORT = 18 + 40     # 58 — start of UDP sport (2 bytes)
    OFFSET_RAD_ID    = 18 + 40 + 8 + 1  # 67 — RADIUS identifier (1 byte)
    OFFSET_IPV6      = 18          # IPv6 header start (for checksum)
    OFFSET_UDP       = 58          # UDP header start (for checksum)

    # Common Virtual Machine (Field Engine) for all streams
    # NOTE: Do NOT randomize the RADIUS Identifier byte — the Authenticator
    # is an MD5 hash that includes the Identifier. Changing it at runtime
    # invalidates the hash and FreeRADIUS rejects with "invalid Authenticator".
    # Traffic uniqueness is achieved via randomized src IPv6 + src UDP port.
    vm_instructions = [
        # Simulate 500 unique clients — increment last 4 bytes of IPv6 src
        STLVmFlowVar(name="src_ip6_suffix", min_value=1, max_value=500, size=4, op="inc"),
        STLVmWrFlowVar(fv_name="src_ip6_suffix", pkt_offset=OFFSET_IPV6_SRC + 12),

        # Randomize source UDP port
        STLVmFlowVar(name="src_port", min_value=1025, max_value=65000, size=2, op="random"),
        STLVmWrFlowVar(fv_name="src_port", pkt_offset=OFFSET_UDP_SPORT),

        # Fix UDP checksum (mandatory for IPv6)
        STLVmFixChecksumHw(l3_offset=OFFSET_IPV6, l4_offset=OFFSET_UDP, l4_type=CTRexVmInsFixHwCs.L4_TYPE_UDP),
    ]

    pps_per_stream = pps_total / 4.0

    stream_start_ola = STLStream(
        name="ola_start",
        packet=STLPktBuilder(pkt=pkt_start_ola, vm=STLScVmRaw(vm_instructions)),
        mode=STLTXCont(pps=pps_per_stream),
        flow_stats=STLFlowStats(pg_id=1)
    )
    stream_stop_ola = STLStream(
        name="ola_stop",
        packet=STLPktBuilder(pkt=pkt_stop_ola, vm=STLScVmRaw(vm_instructions)),
        mode=STLTXCont(pps=pps_per_stream),
        flow_stats=STLFlowStats(pg_id=2)
    )
    stream_start_ather = STLStream(
        name="ather_start",
        packet=STLPktBuilder(pkt=pkt_start_ather, vm=STLScVmRaw(vm_instructions)),
        mode=STLTXCont(pps=pps_per_stream),
        flow_stats=STLFlowStats(pg_id=3)
    )
    stream_stop_ather = STLStream(
        name="ather_stop",
        packet=STLPktBuilder(pkt=pkt_stop_ather, vm=STLScVmRaw(vm_instructions)),
        mode=STLTXCont(pps=pps_per_stream),
        flow_stats=STLFlowStats(pg_id=4)
    )

    return [stream_start_ola, stream_stop_ola, stream_start_ather, stream_stop_ather]


# ══════════════════════════════════════════════════════════════════
# Runner Main Logic
# ══════════════════════════════════════════════════════════════════

def run_radius_load_test(args):
    """Execute the RADIUS load test using dynamically built streams."""
    client = STLClient(server=args.server)
    
    try:
        print(f"[*] Connecting to TRex server at {args.server}...")
        client.connect()
        print(f"[✓] Connected")
        
        client.reset(ports=[args.port])
        print(f"[✓] Port {args.port} acquired and reset")
        
        print(f"[*] Generating streams in-memory...")
        streams = get_radius_streams(
            target_ip=args.target,
            src_ip=args.src_ip,
            src_mac=args.src_mac,
            dst_mac=args.dst_mac,
            vlan_id=args.vlan,
            pps_total=args.pps,
            shared_secret=args.secret.encode()
        )
        
        client.remove_all_streams(ports=[args.port])
        client.add_streams(streams, ports=[args.port])
        print(f"[✓] Streams loaded: {len(streams)}")
        
        print(f"[*] Target: {args.target}:1813")
        print(f"[*] Starting traffic at {args.pps} PPS for {args.duration}s...")
        
        client.start(
            ports=[args.port],
            mult=f"{args.pps}pps",
            duration=args.duration,
            force=True
        )
        print(f"[✓] Traffic started!")
        
        # ── Monitor loop ──
        print("\n" + "=" * 70)
        print(f"{'Time':>6s} | {'TX pps':>10s} | {'RX pps':>10s} | "
              f"{'TX total':>12s} | {'RX total':>12s} | {'Drop %':>7s}")
        print("=" * 70)
        
        start_time = time.time()
        
        while client.is_traffic_active():
            time.sleep(2)
            
            stats = client.get_stats()
            port_stats = stats.get(args.port, {})
            
            elapsed = time.time() - start_time
            tx_pps = port_stats.get('tx_pps', 0)
            rx_pps = port_stats.get('rx_pps', 0)
            tx_pkts = port_stats.get('opackets', 0)
            rx_pkts = port_stats.get('ipackets', 0)
            
            drop_pct = 0
            if tx_pkts > 0:
                drop_pct = ((tx_pkts - rx_pkts) / tx_pkts) * 100
            
            print(f"{elapsed:6.0f}s | {tx_pps:10.0f} | {rx_pps:10.0f} | "
                  f"{tx_pkts:12,d} | {rx_pkts:12,d} | {drop_pct:6.1f}%")
        
        # ── Final stats ──
        print("\n" + "=" * 70)
        print("FINAL RESULTS")
        print("=" * 70)
        
        final_stats = client.get_stats()
        port_final = final_stats.get(args.port, {})
        
        total_tx = port_final.get('opackets', 0)
        total_rx = port_final.get('ipackets', 0)
        total_duration = time.time() - start_time
        avg_pps = total_tx / total_duration if total_duration > 0 else 0
        
        print(f"  Duration:       {total_duration:.1f}s")
        print(f"  TX Packets:     {total_tx:,d}")
        print(f"  RX Packets:     {total_rx:,d}")
        print(f"  Avg TX PPS:     {avg_pps:.0f}")
        print(f"  TX Bytes:       {port_final.get('obytes', 0):,d}")
        print(f"  RX Bytes:       {port_final.get('ibytes', 0):,d}")
        
        if total_tx > 0:
            loss = ((total_tx - total_rx) / total_tx) * 100
            print(f"  Packet Loss:    {loss:.2f}%")
        
        flow_stats = final_stats.get('flow_stats', {})
        stream_names = {1: "OLA-Start", 2: "OLA-Stop", 3: "Ather-Start", 4: "Ather-Stop"}
        for pg_id in [1, 2, 3, 4]:
            if pg_id in flow_stats:
                fs = flow_stats[pg_id]
                name = stream_names.get(pg_id, "Unknown")
                tx = sum(fs.get('tx_pkts', {}).values())
                rx = sum(fs.get('rx_pkts', {}).values())
                print(f"  Stream '{name}': TX={tx:,d} RX={rx:,d}")
        
        print(f"\n[✓] Test complete!")
        return 0
        
    except STLError as e:
        print(f"\n[✗] TRex Error: {e}")
        return 1
    except KeyboardInterrupt:
        print("\n[!] Interrupted by user, stopping traffic...")
        client.stop(ports=[args.port])
        return 2
    finally:
        client.disconnect()
        print("[*] Disconnected from TRex")


def main():
    parser = argparse.ArgumentParser(
        description="RADIUS 500 TPS Load Test via TRex (Standalone)"
    )
    parser.add_argument("--server", "-s", default="127.0.0.1", help="TRex server IP address (default: 127.0.0.1)")
    parser.add_argument("--target", "-t", default="2405:200:5f02:a392:cafe::7", help="FreeRADIUS SR-IOV IPv6 address")
    parser.add_argument("--src-ip", default="2405:200:5f02:b392:200::33", help="TRex server IPv6 on VLAN 392 (bond0.392)")
    parser.add_argument("--src-mac", default="88:e9:a4:59:8b:e4", help="TRex Port 0 MAC (ConnectX-6 ens4f0np0)")
    parser.add_argument("--dst-mac", default="00:22:bd:f8:19:ff", help="Gateway/Router MAC (next-hop to FreeRADIUS)")
    parser.add_argument("--vlan", type=int, default=392, help="802.1Q VLAN ID")
    parser.add_argument("--secret", default="testing123", help="RADIUS shared secret (from clients.conf)")
    parser.add_argument("--pps", "-r", type=int, default=500, help="Packets per second (default: 500)")
    parser.add_argument("--duration", "-d", type=int, default=300, help="Test duration in seconds (default: 300)")
    parser.add_argument("--port", "-p", type=int, default=0, help="TRex port index (default: 0)")
    
    args = parser.parse_args()
    
    print("╔══════════════════════════════════════════════════╗")
    print("║    RADIUS 500 TPS Load Test - TRex Generator    ║")
    print("╚══════════════════════════════════════════════════╝")
    print(f"  Server:   {args.server}")
    print(f"  Target:   [{args.target}]:1813")
    print(f"  Src IP:   {args.src_ip}")
    print(f"  Src MAC:  {args.src_mac}")
    print(f"  Dst MAC:  {args.dst_mac}  (gateway/next-hop)")
    print(f"  VLAN ID:  {args.vlan}")
    print(f"  Secret:   {'*' * len(args.secret)}")
    print(f"  Rate:     {args.pps} PPS")
    print(f"  Duration: {args.duration}s")
    print()
    
    sys.exit(run_radius_load_test(args))


if __name__ == "__main__":
    main()
