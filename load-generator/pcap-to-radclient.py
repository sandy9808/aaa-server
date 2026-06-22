#!/usr/bin/env python3
"""
Convert atp-42 RADIUS Accounting-Request PCAP to radclient attribute lines.

Uses tshark -V (no pyshark dependency). Maps Called-Station-Id to minikube
enterprise APNs: OLA.Electric, Ather.Motors, JIOCIOT2.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ENTERPRISE_APNS = ("OLA.Electric", "Ather.Motors", "JIOCIOT2")

# radclient attribute names in output order (matches FreeRADIUS detail logs)
RADCLIENT_ATTRS = (
    "User-Name",
    "Acct-Status-Type",
    "Called-Station-Id",
    "Calling-Station-Id",
    "Acct-Session-Id",
    "NAS-IPv6-Address",
    "NAS-Identifier",
    "Framed-IP-Address",
    "Acct-Session-Time",
    "Acct-Input-Octets",
    "Acct-Output-Octets",
)

ATTR_RE = re.compile(r"^\s{12}([^:]+):\s*(.+)$")
PACKET_RE = re.compile(r"^RADIUS Protocol")


def _normalize_status(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("Start"):
        return "Start"
    if raw.startswith("Stop"):
        return "Stop"
    if raw.startswith("Interim"):
        return "Interim-Update"
    return raw.split("(")[0].strip()


def _parse_tshark_verbose(text: str) -> list[dict[str, str]]:
    packets: list[dict[str, str]] = []
    current: dict[str, str] | None = None

    for line in text.splitlines():
        if PACKET_RE.match(line):
            if current:
                packets.append(current)
            current = {}
            continue
        if current is None:
            continue
        m = ATTR_RE.match(line)
        if not m:
            continue
        name, value = m.group(1).strip(), m.group(2).strip()
        if name == "Acct-Status-Type":
            value = _normalize_status(value)
        if name in RADCLIENT_ATTRS or name in current:
            current[name] = value

    if current:
        packets.append(current)
    return packets


def _dedupe(packets: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, str]] = []
    for pkt in packets:
        if "Acct-Status-Type" not in pkt:
            continue
        key = (pkt.get("Acct-Session-Id", ""), pkt["Acct-Status-Type"])
        if key in seen:
            continue
        seen.add(key)
        out.append(pkt)
    return out


def _map_apn(pkt: dict[str, str], apn: str) -> dict[str, str]:
    mapped = dict(pkt)
    mapped["Called-Station-Id"] = apn
    calling = mapped.get("Calling-Station-Id", "")
    if calling and "@" not in calling:
        mapped["User-Name"] = f"{calling}@{apn}"
    elif "User-Name" in mapped:
        base = mapped["User-Name"].split("@", 1)[0]
        mapped["User-Name"] = f"{base}@{apn}"
    return mapped


def _to_radclient_line(attrs: dict[str, str]) -> str:
    parts = []
    for name in RADCLIENT_ATTRS:
        if name not in attrs or attrs[name] == "":
            continue
        val = attrs[name]
        if name in ("User-Name", "Called-Station-Id", "Calling-Station-Id", "Acct-Session-Id", "NAS-Identifier"):
            parts.append(f'{name}={val}')
        else:
            parts.append(f"{name}={val}")
    return ", ".join(parts)


def convert_pcap(pcap: Path, output: Path, filter_code: str = "radius.code == 4") -> int:
    if not pcap.is_file():
        raise FileNotFoundError(pcap)

    proc = subprocess.run(
        ["tshark", "-r", str(pcap), "-Y", filter_code, "-V"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or "tshark failed")

    packets = _dedupe(_parse_tshark_verbose(proc.stdout))
    if not packets:
        raise RuntimeError(f"No Accounting-Request packets in {pcap}")

    lines: list[str] = []
    for i, pkt in enumerate(packets):
        apn = ENTERPRISE_APNS[i % len(ENTERPRISE_APNS)]
        lines.append(_to_radclient_line(_map_apn(pkt, apn)))

    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="PCAP → radclient attribute lines")
    parser.add_argument(
        "pcap",
        help="Input PCAP path (e.g. atp-42_23062022.pcap)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=str(Path(__file__).resolve().parent / "atp-42_23062022.radclient.txt"),  # noqa: E501
        help="Output .txt path",
    )
    args = parser.parse_args()

    try:
        count = convert_pcap(Path(args.pcap), Path(args.output))
    except FileNotFoundError as exc:
        print(f"[!] {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"[!] {exc}", file=sys.stderr)
        return 1

    print(f"[✓] Wrote {count} radclient lines → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())