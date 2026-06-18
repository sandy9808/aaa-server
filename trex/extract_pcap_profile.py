#!/usr/bin/env python3
"""
Extract RADIUS attribute templates from a production PCAP and emit
pcap_profile.json for trex_radius_runner.py --profile-file.

Usage:
  python3 extract_pcap_profile.py /path/to/atp-42_23062022.pcap
"""

import argparse
import json
import struct
import sys

try:
    from scapy.all import rdpcap, UDP
except ImportError:
    print("[!] pip install scapy", file=sys.stderr)
    sys.exit(1)


def parse_attrs(raw: bytes) -> dict:
    pos = 20
    out = {}
    while pos < len(raw):
        if pos + 2 > len(raw):
            break
        t, l = struct.unpack("BB", raw[pos : pos + 2])
        if l < 2:
            break
        val = raw[pos + 2 : pos + l]
        if t == 1:
            out["user_name_sample"] = val.decode("utf-8", errors="replace")
        elif t == 30:
            out["called_station"] = val.decode("utf-8", errors="replace")
        elif t == 31:
            out["calling_station"] = val.decode("utf-8", errors="replace")
        elif t == 32:
            out["nas_identifier"] = val.decode("utf-8", errors="replace")
        elif t == 95:
            out["nas_ipv6_hex"] = val.hex()
        elif t == 40 and len(val) == 4:
            out["acct_status_type"] = struct.unpack("!I", val)[0]
        elif t == 96:
            out["framed_interface_id_hex"] = val.hex()
        elif t == 97:
            out["framed_ipv6_prefix_hex"] = val.hex()
        elif t == 26 and len(val) >= 6:
            vtype = val[4]
            vlen = val[5]
            vval = val[6 : 6 + vlen - 2]
            key = f"vsa_{vtype}"
            if vtype in (8, 9, 18):
                out[key] = vval.decode("utf-8", errors="replace")
            else:
                out[key] = vval.hex()
        pos += l
    return out


def main():
    parser = argparse.ArgumentParser(description="Extract RADIUS profile from PCAP")
    parser.add_argument("pcap", help="Path to PCAP file")
    parser.add_argument("-o", "--output", default="pcap_profile.json")
    args = parser.parse_args()

    pkts = rdpcap(args.pcap)
    profiles = []
    status_counts = {}

    for pkt in pkts:
        if not pkt.haslayer(UDP) or pkt[UDP].dport != 1813:
            continue
        raw = bytes(pkt[UDP].payload)
        if len(raw) < 20:
            continue
        parsed = parse_attrs(raw)
        st = parsed.get("acct_status_type", 0)
        status_counts[st] = status_counts.get(st, 0) + 1
        if parsed.get("called_station") and len(profiles) < 5:
            profiles.append(parsed)

    result = {
        "source_pcap": args.pcap,
        "accounting_requests": sum(status_counts.values()),
        "status_distribution": status_counts,
        "sample_packets": profiles,
        "imsi_prefix": (
            profiles[0]["calling_station"][:8]
            if profiles and profiles[0].get("calling_station")
            else "91575325"
        ),
    }

    with open(args.output, "w") as f:
        json.dump(result, f, indent=2)

    print(f"[✓] Wrote {args.output} ({result['accounting_requests']} acct requests)")


if __name__ == "__main__":
    main()