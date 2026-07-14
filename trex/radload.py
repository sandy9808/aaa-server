#!/usr/bin/env python3
"""
TRex RADIUS load test — single self-contained script.

Generates production-realistic RADIUS Accounting-Request traffic (500 TPS)
aligned with atp-42_23062022.pcap:
  - Dual-stack Framed-Interface-Id (96) + Framed-IPv6-Prefix (97)
  - 3 APNs: OLA.Electric, Ather.Motors, JIOCIOT2 (Start/Stop each)
  - Production MCC-MNC codes (SGSN 405861, GGSN 405874, RAT 405864)
  - 256 RADIUS identifiers per stream (valid MD5 authenticators)
  - Field Engine: IPv6 src suffix + UDP sport randomization

── How to run on indrahost ──────────────────────────────────────

  Step 1 — Start TRex server (terminal 1):

    cp trex/trex_cfg.yaml /etc/trex_cfg_radius.yaml
    /opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml

  Step 2 — Run load test (terminal 2):

    cp trex/radload.py /opt/trex/v3.06/
    cd /opt/trex/v3.06
    python3 radload.py --pps 500 --duration 300

  Optional overrides:

    python3 radload.py --target 2405:200:5f02:a392:cafe::7 --pps 500
    python3 radload.py --no-vlan
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import struct
import sys
import time
from typing import List, Tuple

# ── TRex client library (STL mode only) ──────────────────────────
_TREX_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "automation", "trex_control_plane", "interactive"),
    "/opt/trex/v3.06/automation/trex_control_plane/interactive",
    "/opt/trex/automation/trex_control_plane/interactive",
]
for _path in _TREX_PATHS:
    if os.path.isdir(_path):
        sys.path.insert(0, _path)
        break
else:
    print("[!] TRex client library not found. Start the TRex server first:")
    print("    /opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml")
    print("[!] Searched:")
    for _path in _TREX_PATHS:
        print(f"    {_path}")
    sys.exit(1)

from trex.stl.api import *  # noqa: E402,F403
from scapy.all import Dot1Q  # noqa: E402

# ── RADIUS packet constants (from atp-42_23062022.pcap) ─────────
VENDOR_3GPP = 0x000028AF
SGSN_MCC_MNC = "405861"
GGSN_MCC_MNC = "405874"
RAT_MCC_MNC = "405864"
IMSI_MCC_MNC = "405874"
NAS_IPV6_HEX = "240502000350eeee0010197600000001"
FRAMED_INTERFACE_ID = bytes.fromhex("000000002c4a9802")
FRAMED_IPV6_PREFIX = bytes.fromhex("004024050203500375c6")
VSA_USER_LOCATION = bytes.fromhex("240502000310eeee0010333100000001")
VSA_MS_TIMEZONE = bytes.fromhex("240502000350eeee0010333100000001")
VSA_SECONDARY_RAT = bytes.fromhex("82044578002a0445780011ab23")

DEFAULT_STREAMS: List[Tuple[str, str, int, int]] = [
    ("ola_start", "OLA.Electric", 1, 1),
    ("ola_interim", "OLA.Electric", 3, 2),
    ("ola_stop", "OLA.Electric", 2, 3),
    ("ather_start", "Ather.Motors", 1, 4),
    ("ather_interim", "Ather.Motors", 3, 5),
    ("ather_stop", "Ather.Motors", 2, 6),
    ("jio_start", "JIOCIOT2", 1, 7),
    ("jio_interim", "JIOCIOT2", 3, 8),
    ("jio_stop", "JIOCIOT2", 2, 9),
]
STREAM_WEIGHTS = [11, 11, 11, 11, 11, 11, 11, 11, 12]

IMSI_PREFIX = "91575325"
NAS_IDENTIFIER = "PGW"
GPRS_QOS = b"08-009000CCC_VF_GPRS_PRE"

# Ether(14) / Dot1Q(4) / IPv6(40) / UDP(8) / RADIUS
OFF_IPV6 = 18
OFF_UDP = 58
OFF_IPV6_SRC = 38
OFF_UDP_SPORT = 58
# Ether(14) / IPv4(20) / UDP(8) / RADIUS
OFF_IPV4 = 14
OFF_IPV4_SRC = 26
OFF_UDP_IPV4 = 34
OFF_UDP_SPORT_IPV4 = 34


def build_attr(attr_type: int, value) -> bytes:
    if isinstance(value, str):
        value = value.encode()
    return struct.pack("BB", attr_type, 2 + len(value)) + value


def build_vsa(vendor_id: int, vsa_type: int, vsa_value) -> bytes:
    if isinstance(vsa_value, str):
        vsa_value = vsa_value.encode()
    vsa_sub = struct.pack("BB", vsa_type, 2 + len(vsa_value)) + vsa_value
    outer_len = 2 + 4 + len(vsa_sub)
    return struct.pack("BB", 26, outer_len) + struct.pack("!I", vendor_id) + vsa_sub


def generate_imsi() -> str:
    suffix = random.randint(1000000, 9999999)
    return f"{IMSI_PREFIX}{suffix:07d}"[:15]


def generate_session_id(prefix: str = "240502000350EEEE00103331") -> str:
    return f"{prefix}{os.urandom(5).hex().upper()}"


def generate_framed_ip() -> bytes:
    return struct.pack("!I", (10 << 24) | random.randint(0, 0xFFFFFF))


def generate_msisdn() -> str:
    return f"9198{random.randint(10000000, 99999999)}"


def generate_imei() -> str:
    return f"35{random.randint(1000000000000, 9999999999999)}"


def generate_sgsn_addr() -> str:
    return f"10.20.{random.randint(1, 254)}.{random.randint(1, 254)}"


def build_radius_accounting_request(
    called_station: str,
    acct_status_type: int,
    shared_secret: bytes,
    identifier: int = 0x42,
    session_id: bytes | None = None,
    imsi: str | None = None,
    msisdn: str | None = None,
    imei: str | None = None,
    sgsn_addr: str | None = None,
    framed_ip: bytes | None = None,
    input_octets: int | None = None,
    output_octets: int | None = None,
    input_packets: int | None = None,
    output_packets: int | None = None,
    session_time: int | None = None,
    interim_interval: int = 60,
) -> bytes:
    called_station_b = (called_station.encode()
                        if isinstance(called_station, str) else called_station)

    imsi = imsi or generate_imsi()
    user_name = f"{imsi}@{called_station_b.decode()}".encode()
    session_id = session_id or generate_session_id().encode()
    framed_ip = framed_ip or generate_framed_ip()

    attrs = bytearray()
    attrs += build_attr(1, user_name)
    attrs += build_attr(95, bytes.fromhex(NAS_IPV6_HEX))
    attrs += build_attr(32, NAS_IDENTIFIER.encode())
    attrs += build_attr(6, struct.pack("!I", 2))
    attrs += build_attr(7, struct.pack("!I", 7))
    attrs += build_attr(8, framed_ip)

    attrs += build_attr(96, FRAMED_INTERFACE_ID)
    attrs += build_attr(97, FRAMED_IPV6_PREFIX)

    attrs += build_attr(30, called_station_b)
    attrs += build_attr(31, (msisdn or generate_msisdn()).encode())
    attrs += build_attr(40, struct.pack("!I", acct_status_type))

    if acct_status_type in (2, 3):
        in_oct = input_octets if input_octets is not None else random.randint(1000, 500000)
        out_oct = output_octets if output_octets is not None else random.randint(1000, 500000)
        in_pkt = input_packets if input_packets is not None else random.randint(50, 25000)
        out_pkt = output_packets if output_packets is not None else random.randint(50, 25000)
        attrs += build_attr(42, struct.pack("!I", in_oct))
        attrs += build_attr(43, struct.pack("!I", out_oct))
        attrs += build_attr(47, struct.pack("!I", in_pkt))
        attrs += build_attr(48, struct.pack("!I", out_pkt))

    attrs += build_attr(44, session_id)
    attrs += build_attr(45, struct.pack("!I", 2))

    if acct_status_type in (2, 3):
        s_time = session_time if session_time is not None else random.randint(60, 7200)
        attrs += build_attr(46, struct.pack("!I", s_time))
        attrs += build_attr(85, struct.pack("!I", interim_interval))
        if acct_status_type == 2:
            attrs += build_attr(49, struct.pack("!I", 1))
    else:
        # Include Acct-Interim-Interval in Start packets too
        attrs += build_attr(85, struct.pack("!I", interim_interval))

    attrs += build_attr(61, struct.pack("!I", 18))
    attrs += build_attr(52, struct.pack("!I", 0))
    attrs += build_attr(53, struct.pack("!I", 0))
    attrs += build_attr(55, struct.pack("!I", int(time.time())))

    v = VENDOR_3GPP
    attrs += build_vsa(v, 1, f"{IMSI_MCC_MNC}{imsi[6:]}".encode())
    attrs += build_vsa(v, 2, struct.pack("!I", random.randint(0, 0xFFFFFF)))
    attrs += build_vsa(v, 3, struct.pack("!I", 0))
    attrs += build_vsa(v, 5, GPRS_QOS)
    attrs += build_vsa(v, 6, (sgsn_addr or generate_sgsn_addr()).encode())
    attrs += build_vsa(v, 8, SGSN_MCC_MNC.encode())
    attrs += build_vsa(v, 9, GGSN_MCC_MNC.encode())
    attrs += build_vsa(v, 10, b"5")
    attrs += build_vsa(v, 12, b"0")
    attrs += build_vsa(v, 13, b"0000")
    attrs += build_vsa(v, 15, VSA_USER_LOCATION)
    attrs += build_vsa(v, 16, VSA_MS_TIMEZONE)
    attrs += build_vsa(v, 18, RAT_MCC_MNC.encode())
    attrs += build_vsa(v, 20, (imei or generate_imei()).encode())
    attrs += build_vsa(v, 21, struct.pack("!B", 6))
    attrs += build_vsa(v, 22, VSA_SECONDARY_RAT)
    attrs += build_vsa(v, 23, struct.pack("!H", 0x2200))

    code = 4
    radius_length = 20 + len(attrs)
    header = struct.pack("!BBH", code, identifier, radius_length)
    authenticator = hashlib.md5(
        header + b"\x00" * 16 + bytes(attrs) + shared_secret
    ).digest()
    return header + authenticator + bytes(attrs)


def get_radius_streams(target_ip, src_ip, src_mac, dst_mac,
                       vlan_id, pps_total, shared_secret, no_vlan,
                       use_ipv4=False):
    stream_configs = DEFAULT_STREAMS
    weights = STREAM_WEIGHTS

    if use_ipv4:
        vm = STLScVmRaw([
            STLVmFlowVar(name="src_suffix", min_value=1, max_value=500,
                         size=4, op="inc"),
            STLVmWrFlowVar(fv_name="src_suffix", pkt_offset=OFF_IPV4_SRC),
            STLVmFlowVar(name="sport", min_value=1025, max_value=65000,
                         size=2, op="random"),
            STLVmWrFlowVar(fv_name="sport", pkt_offset=OFF_UDP_SPORT_IPV4),
            STLVmFixChecksumHw(l3_offset=OFF_IPV4, l4_offset=OFF_UDP_IPV4,
                               l4_type=CTRexVmInsFixHwCs.L4_TYPE_UDP),
        ])
    else:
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

    session_pools = {}
    for _, apn, _, _ in stream_configs:
        if apn not in session_pools:
            session_pools[apn] = []
            for _ in range(256):
                session_pools[apn].append({
                    "imsi": generate_imsi(),
                    "msisdn": generate_msisdn(),
                    "imei": generate_imei(),
                    "sgsn_addr": generate_sgsn_addr(),
                    "session_id": generate_session_id(),
                    "framed_ip": generate_framed_ip(),
                })

    stream_groups = {"start": [], "interim": [], "stop": []}

    for idx, (name, apn, status_type, pg_id) in enumerate(stream_configs):
        pps_per_stream = pps_total * (weights[idx] / total_weight)
        status_name = "Start" if status_type == 1 else ("Interim" if status_type == 3 else "Stop")

        l2 = Ether(src=src_mac, dst=dst_mac)
        if not no_vlan:
            l2 = l2 / Dot1Q(vlan=vlan_id)
        if use_ipv4:
            from scapy.all import IP  # noqa: WPS433
            base_pkt = l2 / IP(src=src_ip, dst=target_ip) / UDP(sport=1024 + pg_id, dport=1813)
        else:
            base_pkt = l2 / IPv6(src=src_ip, dst=target_ip) / UDP(sport=1024 + pg_id, dport=1813)

        for rid in range(256):
            sess_data = session_pools[apn][rid]
            payload = build_radius_accounting_request(
                called_station=apn,
                acct_status_type=status_type,
                shared_secret=shared_secret,
                identifier=rid,
                session_id=sess_data["session_id"].encode(),
                imsi=sess_data["imsi"],
                msisdn=sess_data["msisdn"],
                imei=sess_data["imei"],
                sgsn_addr=sess_data["sgsn_addr"],
                framed_ip=sess_data["framed_ip"],
                input_octets=25000 if status_type == 3 else (50000 if status_type == 2 else 0),
                output_octets=35000 if status_type == 3 else (70000 if status_type == 2 else 0),
                input_packets=1200 if status_type == 3 else (2400 if status_type == 2 else 0),
                output_packets=1500 if status_type == 3 else (3000 if status_type == 2 else 0),
                session_time=60 if status_type == 3 else (120 if status_type == 2 else 0),
                interim_interval=60,
            )
            pkt = base_pkt / Raw(load=payload)
            stream_groups[status_name.lower()].append(STLStream(
                name=f"{name}_id{rid}",
                packet=STLPktBuilder(pkt=pkt, vm=vm),
                mode=STLTXCont(pps=pps_per_stream / 256),
                flow_stats=STLFlowStats(pg_id=pg_id) if rid == 0 else None,
            ))

        print(f"    [{name:14s}]  APN={apn:14s}  "
              f"{status_name:8s}  "
              f"pg_id={pg_id}  {pps_per_stream:.0f} PPS  {len(pkt)}B")

    return stream_groups


def run_radius_load_test(args) -> int:
    client = STLClient(server=args.server)
    secret = args.secret.encode()

    try:
        print(f"\n[*] Connecting to TRex server at {args.server}...")
        client.connect()
        print("[✓] Connected")

        client.reset(ports=[args.port])
        print(f"[✓] Port {args.port} acquired and reset")

        print("[*] Generating PCAP-realistic streams...")
        stream_groups = get_radius_streams(
            target_ip=args.target,
            src_ip=args.src_ip,
            src_mac=args.src_mac,
            dst_mac=args.dst_mac,
            vlan_id=args.vlan,
            pps_total=args.pps,
            shared_secret=secret,
            no_vlan=args.no_vlan,
            use_ipv4=args.ipv4,
        )

        phase_duration = max(1, args.duration // 3)
        phases = ["start", "interim", "stop"]
        
        t_total = time.time()
        for phase in phases:
            client.remove_all_streams(ports=[args.port])
            streams = stream_groups[phase]
            client.add_streams(streams, ports=[args.port])
            print(f"\n[✓] Phase '{phase.upper()}': {len(streams)} streams loaded")

            print(f"[*] Sending to [{args.target}]:1813 via {args.dst_mac}")
            print(f"[*] Starting {args.pps} PPS for {phase_duration}s...\n")

            client.start(
                ports=[args.port],
                mult=f"{args.pps}pps",
                duration=phase_duration,
                force=True,
            )
            print(f"[✓] Traffic started for phase '{phase}'!\n")

            hdr = (f"{'Time':>7s} │ {'TX PPS':>9s} │ {'RX PPS':>9s} │ "
                   f"{'TX Total':>11s} │ {'RX Total':>11s} │ {'Drop%':>6s}")
            sep = "─" * len(hdr)
            print(sep)
            print(hdr)
            print(sep)

            while client.is_traffic_active():
                time.sleep(2)
                s = client.get_stats().get(args.port, {})
                tx = s.get("opackets", 0)
                rx = s.get("ipackets", 0)
                dp = (tx - rx) / tx * 100 if tx else 0
                el = time.time() - t_total
                print(f"{el:6.0f}s │ {s.get('tx_pps', 0):9.0f} │ "
                      f"{s.get('rx_pps', 0):9.0f} │ {tx:11,d} │ "
                      f"{rx:11,d} │ {dp:5.1f}%")

        print(f"\n[✓] TRex run completed successfully (Total time: {time.time() - t_total:.0f}s)")
        fs = client.get_stats()
        p = fs.get(args.port, {})
        dur = time.time() - t_total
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

        names = {s[3]: f"{s[1]}-{'Start' if s[2] == 1 else ('Interim' if s[2] == 3 else 'Stop')}"
                 for s in DEFAULT_STREAMS}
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
        description="RADIUS 500 TPS load test via TRex (single-file runner)",
    )
    parser.add_argument("--server", "-s", default="127.0.0.1",
                        help="TRex daemon address (default: 127.0.0.1)")
    parser.add_argument("--target", "-t", default="2405:200:5f02:a392:cafe::7")
    parser.add_argument("--src-ip", default="2405:200:5f02:b392:200::33")
    parser.add_argument("--src-mac", default="88:e9:a4:59:8b:e4")
    parser.add_argument("--dst-mac", default="00:22:bd:f8:19:ff")
    parser.add_argument("--vlan", type=int, default=392)
    parser.add_argument("--secret", default="testing123")
    parser.add_argument("--pps", "-r", type=int, default=500)
    parser.add_argument("--duration", "-d", type=int, default=300)
    parser.add_argument("--port", "-p", type=int, default=0)
    parser.add_argument("--no-vlan", action="store_true",
                        help="Omit 802.1Q tag (match untagged production captures)")
    parser.add_argument("--ipv4", action="store_true",
                        help="Use IPv4 L3 in STL streams")
    args = parser.parse_args()

    if args.ipv4 and args.src_ip == "2405:200:5f02:b392:200::33":
        args.src_ip = args.src_ip if args.src_ip != "2405:200:5f02:b392:200::33" else "10.0.0.33"

    print("╔═══════════════════════════════════════════════════════╗")
    print("║  RADIUS 500 TPS — PCAP-Realistic TRex Generator      ║")
    print("╚═══════════════════════════════════════════════════════╝")
    print("  Mode       : TRex STL")
    print(f"  Target     : [{args.target}]:1813")
    print(f"  Streams    : {len(DEFAULT_STREAMS)} (3 APNs × Start/Interim/Stop)")
    print(f"  Rate       : {args.pps} PPS")
    print(f"  Duration   : {args.duration}s")
    sys.exit(run_radius_load_test(args))


if __name__ == "__main__":
    main()
