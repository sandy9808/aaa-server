#!/usr/bin/env python3
"""
TRex RADIUS 500 TPS Load Test Runner (Production-Realistic)

Generates RADIUS Accounting-Request traffic aligned with atp-42_23062022.pcap:
  - Dual-stack Framed-Interface-Id (96) + Framed-IPv6-Prefix (97)
  - 3 APNs: OLA.Electric, Ather.Motors, JIOCIOT2 (Start/Stop each)
  - Production MCC-MNC codes (SGSN 405861, GGSN 405874, RAT 405864)
  - 256 RADIUS identifiers per stream (valid MD5 authenticators)
  - Field Engine: IPv6 src suffix + UDP sport randomization

Usage:
  python3 trex_radius_runner.py --duration 300 --pps 500
  python3 trex_radius_runner.py --profile-file pcap_profile.json
"""

import argparse
import json
import os
import sys
import time

_trex_paths = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "automation", "trex_control_plane", "interactive"),
    "/opt/trex/v3.06/automation/trex_control_plane/interactive",
    "/opt/trex/automation/trex_control_plane/interactive",
]
for _p in _trex_paths:
    if os.path.isdir(_p):
        sys.path.insert(0, _p)
        break
else:
    print("[!] TRex client library not found. Searched:")
    for _p in _trex_paths:
        print(f"    {_p}")
    sys.exit(1)

from trex.stl.api import *  # noqa: E402,F403
from scapy.all import Dot1Q  # noqa: E402

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_PROFILE_DIRS = [
    _SCRIPT_DIR,
    os.path.join(_SCRIPT_DIR, "trex"),
    "/opt/trex/v3.06",
    "/opt/trex/v3.06/trex",
    "/opt/trex",
]
for _d in _PROFILE_DIRS:
    if os.path.isfile(os.path.join(_d, "radius_packet_profile.py")):
        sys.path.insert(0, _d)
        break
else:
    print("[!] radius_packet_profile.py not found. Searched:")
    for _d in _PROFILE_DIRS:
        print(f"    {_d}")
    print("[!] Copy trex/radius_packet_profile.py next to radload.py, e.g.:")
    print("    cp trex/radius_packet_profile.py /opt/trex/v3.06/")
    sys.exit(1)

from radius_packet_profile import (  # noqa: E402
    PacketProfile,
    build_radius_accounting_request,
    DEFAULT_STREAMS,
)

# Ether(14) / Dot1Q(4) / IPv6(40) / UDP(8) / RADIUS
OFF_IPV6 = 18
OFF_UDP = 58
OFF_IPV6_SRC = 38
OFF_UDP_SPORT = 58


def load_profile(path: str) -> PacketProfile:
    """Merge PCAP-extracted JSON into PacketProfile."""
    profile = PacketProfile()
    if not path:
        return profile
    with open(path) as f:
        data = json.load(f)
    if data.get("imsi_prefix"):
        profile.imsi_prefix = data["imsi_prefix"]
    samples = data.get("sample_packets", [])
    if samples:
        s = samples[0]
        if s.get("nas_ipv6_hex"):
            profile.nas_ipv6_hex = s["nas_ipv6_hex"]
        if s.get("nas_identifier"):
            profile.nas_identifier = s["nas_identifier"]
        if s.get("framed_interface_id_hex"):
            profile.framed_interface_id = bytes.fromhex(s["framed_interface_id_hex"])
        if s.get("framed_ipv6_prefix_hex"):
            profile.framed_ipv6_prefix = bytes.fromhex(s["framed_ipv6_prefix_hex"])
        if s.get("vsa_8"):
            profile.sgsn_mcc_mnc = s["vsa_8"]
        if s.get("vsa_9"):
            profile.ggsn_mcc_mnc = s["vsa_9"]
        if s.get("vsa_18"):
            profile.rat_mcc_mnc = s["vsa_18"]
    return profile


def get_radius_streams(target_ip, src_ip, src_mac, dst_mac,
                       vlan_id, pps_total, shared_secret, profile, no_vlan):
    """
    Build 6 streams (3 APNs × Start/Stop) with PCAP-realistic payloads.
    """
    stream_configs = profile.streams or DEFAULT_STREAMS
    weights = profile.stream_weights
    if len(weights) != len(stream_configs):
        weights = [1] * len(stream_configs)

    vm = STLScVmRaw([
        STLVmFlowVar(name="src_suffix", min_value=1, max_value=500,
                     size=4, op="inc"),
        STLVmWrFlowVar(fv_name="src_suffix", pkt_offset=OFF_IPV6_SRC),
        STLVmFlowVar(name="sport", min_value=1025, max_value=65000,
                     size=2, op="random"),
        STLVmWrFlowVar(fv_name="sport", pkt_offset=OFF_UDP_SPORT),
        STLVmFixChecksumHw(l3_offset=OFF_IPV6, l4_offset=OFF_UDP,
                           l4_type=CTRexVmInsFixHwCs.L4_TYPE_UDP),
    ])

    total_weight = sum(weights)
    streams = []

    for idx, (name, apn, status_type, pg_id) in enumerate(stream_configs):
        pps_per_stream = pps_total * (weights[idx] / total_weight)

        l2 = Ether(src=src_mac, dst=dst_mac)
        if not no_vlan and profile.include_vlan:
            l2 = l2 / Dot1Q(vlan=vlan_id)
        base_pkt = l2 / IPv6(src=src_ip, dst=target_ip) / UDP(sport=1024 + pg_id, dport=1813)

        for rid in range(256):
            payload = build_radius_accounting_request(
                called_station=apn,
                acct_status_type=status_type,
                shared_secret=shared_secret,
                identifier=rid,
                profile=profile,
            )
            pkt = base_pkt / Raw(load=payload)
            stream = STLStream(
                name=f"{name}_id{rid}",
                packet=STLPktBuilder(pkt=pkt, vm=vm),
                mode=STLTXCont(pps=pps_per_stream / 256),
                flow_stats=STLFlowStats(pg_id=pg_id) if rid == 0 else None,
            )
            streams.append(stream)

        pkt_len = len(pkt)
        print(f"    [{name:14s}]  APN={apn:14s}  "
              f"{'Start' if status_type == 1 else 'Stop ':5s}  "
              f"pg_id={pg_id}  {pps_per_stream:.0f} PPS  {pkt_len}B")

    return streams


def run_radius_load_test(args):
    client = STLClient(server=args.server)
    profile = load_profile(args.profile_file)
    secret = args.secret.encode()

    try:
        print(f"\n[*] Connecting to TRex server at {args.server}...")
        client.connect()
        print("[✓] Connected")

        client.reset(ports=[args.port])
        print(f"[✓] Port {args.port} acquired and reset")

        print("[*] Generating PCAP-realistic streams...")
        streams = get_radius_streams(
            target_ip=args.target,
            src_ip=args.src_ip,
            src_mac=args.src_mac,
            dst_mac=args.dst_mac,
            vlan_id=args.vlan,
            pps_total=args.pps,
            shared_secret=secret,
            profile=profile,
            no_vlan=args.no_vlan,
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
        print("[✓] Traffic started!\n")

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
            tx = s.get("opackets", 0)
            rx = s.get("ipackets", 0)
            dp = (tx - rx) / tx * 100 if tx else 0
            el = time.time() - t0
            print(f"{el:6.0f}s │ {s.get('tx_pps', 0):9.0f} │ "
                  f"{s.get('rx_pps', 0):9.0f} │ {tx:11,d} │ "
                  f"{rx:11,d} │ {dp:5.1f}%")

        fs = client.get_stats()
        p = fs.get(args.port, {})
        dur = time.time() - t0
        ttx = p.get("opackets", 0)
        trx = p.get("ipackets", 0)

        print(f"\n{'═' * 60}")
        print("  FINAL RESULTS")
        print(f"{'═' * 60}")
        print(f"  Duration       : {dur:.1f}s")
        print(f"  TX Packets     : {ttx:,d}")
        print(f"  RX Packets     : {trx:,d}")
        if dur:
            print(f"  Avg TX PPS     : {ttx / dur:.0f}")
        print(f"  TX Bytes       : {p.get('obytes', 0):,d}")
        print(f"  RX Bytes       : {p.get('ibytes', 0):,d}")
        if ttx:
            print(f"  Packet Loss    : {(ttx - trx) / ttx * 100:.2f}%")
            print("  (NOTE: RX loss expected — responses go to kernel bond0.392)")

        names = {s[3]: f"{s[1]}-{'Start' if s[2] == 1 else 'Stop'}"
                 for s in (profile.streams or DEFAULT_STREAMS)}
        print()
        for pg_id, name in sorted(names.items()):
            pg_data = fs.get("flow_stats", {}).get(pg_id)
            if pg_data:
                stx = sum(pg_data.get("tx_pkts", {}).values())
                srx = sum(pg_data.get("rx_pkts", {}).values())
                print(f"  {name:18s} : TX={stx:>8,d}  RX={srx:>8,d}")

        print("\n[✓] Test complete!")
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


def main():
    parser = argparse.ArgumentParser(
        description="RADIUS 500 TPS Load Test via TRex (PCAP-realistic)",
    )
    parser.add_argument("--server", "-s", default="127.0.0.1")
    parser.add_argument("--target", "-t", default="2405:200:5f02:a392:cafe::7")
    parser.add_argument("--src-ip", default="2405:200:5f02:b392:200::33")
    parser.add_argument("--src-mac", default="88:e9:a4:59:8b:e4")
    parser.add_argument("--dst-mac", default="00:22:bd:f8:19:ff")
    parser.add_argument("--vlan", type=int, default=392)
    parser.add_argument("--secret", default="testing123")
    parser.add_argument("--pps", "-r", type=int, default=500)
    parser.add_argument("--duration", "-d", type=int, default=300)
    parser.add_argument("--port", "-p", type=int, default=0)
    parser.add_argument("--profile-file", default="",
                        help="JSON from extract_pcap_profile.py")
    parser.add_argument("--no-vlan", action="store_true",
                        help="Omit 802.1Q tag (match untagged production captures)")

    args = parser.parse_args()

    if not args.profile_file:
        for _d in _PROFILE_DIRS:
            _candidate = os.path.join(_d, "pcap_profile.json")
            if os.path.isfile(_candidate):
                args.profile_file = _candidate
                break

    n_streams = len(DEFAULT_STREAMS)
    print("╔═══════════════════════════════════════════════════════╗")
    print("║  RADIUS 500 TPS — PCAP-Realistic TRex Generator      ║")
    print("╚═══════════════════════════════════════════════════════╝")
    print(f"  Target     : [{args.target}]:1813")
    print(f"  Streams    : {n_streams} (3 APNs × Start/Stop)")
    print(f"  Rate       : {args.pps} PPS")
    print(f"  Duration   : {args.duration}s")
    if args.profile_file:
        print(f"  Profile    : {args.profile_file}")

    sys.exit(run_radius_load_test(args))


if __name__ == "__main__":
    main()