"""
Production RADIUS packet profile derived from atp-42_23062022.pcap and
test_rad_MUM_211125.pcap analysis (see pcap_vs_script_comparison.md).

Shared by trex_radius_runner.py and generate_dummy_packets.py.
"""

from __future__ import annotations

import os
import random
import struct
import time
from dataclasses import dataclass, field
from typing import List, Tuple

# 3GPP vendor ID (10415) — Jio uses 0x28AF in production captures
VENDOR_3GPP = 0x000028AF

# MCC-MNC codes aligned with production PCAP analysis
SGSN_MCC_MNC = "405861"
GGSN_MCC_MNC = "405874"
RAT_MCC_MNC = "405864"
IMSI_MCC_MNC = "405874"

# NAS-IPv6 from production (PGW source)
NAS_IPV6_HEX = "240502000350eeee0010197600000001"

# Dual-stack subscriber allocation (Types 96/97 from production)
FRAMED_INTERFACE_ID = bytes.fromhex("000000002c4a9802")
FRAMED_IPV6_PREFIX = bytes.fromhex("004024050203500375c6")

# 3GPP location / timezone VSAs (from atp-42_23062022.pcap)
VSA_USER_LOCATION = bytes.fromhex("240502000310eeee0010333100000001")
VSA_MS_TIMEZONE = bytes.fromhex("240502000350eeee0010333100000001")
VSA_SECONDARY_RAT = bytes.fromhex("82044578002a0445780011ab23")

# Stream distribution: 3 APNs × Start/Stop = 6 streams (production ratios)
# OLA 33%, Ather 33%, JIOCIOT2 34% — each split 50/50 Start/Stop
DEFAULT_STREAMS: List[Tuple[str, str, int, int]] = [
    ("ola_start", "OLA.Electric", 1, 1),
    ("ola_stop", "OLA.Electric", 2, 2),
    ("ather_start", "Ather.Motors", 1, 3),
    ("ather_stop", "Ather.Motors", 2, 4),
    ("jio_start", "JIOCIOT2", 1, 5),
    ("jio_stop", "JIOCIOT2", 2, 6),
]

STREAM_WEIGHTS = [17, 17, 17, 17, 16, 16]  # sums to 100


@dataclass
class PacketProfile:
    """Runtime-tunable profile for RADIUS Accounting-Request construction."""

    imsi_prefix: str = "91575325"
    nas_ipv6_hex: str = NAS_IPV6_HEX
    nas_identifier: str = "PGW"
    gprs_qos: bytes = b"08-009000CCC_VF_GPRS_PRE"
    sgsn_mcc_mnc: str = SGSN_MCC_MNC
    ggsn_mcc_mnc: str = GGSN_MCC_MNC
    rat_mcc_mnc: str = RAT_MCC_MNC
    imsi_mcc_mnc: str = IMSI_MCC_MNC
    framed_interface_id: bytes = field(default_factory=lambda: FRAMED_INTERFACE_ID)
    framed_ipv6_prefix: bytes = field(default_factory=lambda: FRAMED_IPV6_PREFIX)
    streams: List[Tuple[str, str, int, int]] = field(
        default_factory=lambda: list(DEFAULT_STREAMS)
    )
    stream_weights: List[int] = field(default_factory=lambda: list(STREAM_WEIGHTS))
    include_dual_stack: bool = True
    include_vlan: bool = True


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


def generate_imsi(profile: PacketProfile) -> str:
    suffix = random.randint(1000000, 9999999)
    return f"{profile.imsi_prefix}{suffix:07d}"[:15]


def generate_session_id(prefix: str = "240502000350EEEE00103331") -> str:
    suffix = os.urandom(5).hex().upper()
    return f"{prefix}{suffix}"


def generate_framed_ip() -> bytes:
    return struct.pack("!I", (10 << 24) | random.randint(0, 0xFFFFFF))


def build_radius_accounting_request(
    called_station: str,
    acct_status_type: int,
    shared_secret: bytes,
    identifier: int = 0x42,
    profile: PacketProfile | None = None,
) -> bytes:
    """
    Build RFC 2866 Accounting-Request with production-realistic attributes.
    Authenticator: MD5(Code + ID + Length + 16_zeros + Attrs + Secret)
    """
    profile = profile or PacketProfile()

    if isinstance(called_station, str):
        called_station_b = called_station.encode()
    else:
        called_station_b = called_station

    imsi = generate_imsi(profile)
    user_name = f"{imsi}@{called_station_b.decode()}".encode()
    session_id = generate_session_id().encode()
    framed_ip = generate_framed_ip()

    attrs = bytearray()
    attrs += build_attr(1, user_name)
    attrs += build_attr(95, bytes.fromhex(profile.nas_ipv6_hex))
    attrs += build_attr(32, profile.nas_identifier.encode())
    attrs += build_attr(6, struct.pack("!I", 2))
    attrs += build_attr(7, struct.pack("!I", 7))
    attrs += build_attr(8, framed_ip)

    if profile.include_dual_stack:
        attrs += build_attr(96, profile.framed_interface_id)
        attrs += build_attr(97, profile.framed_ipv6_prefix)

    attrs += build_attr(30, called_station_b)
    attrs += build_attr(31, imsi.encode())
    attrs += build_attr(40, struct.pack("!I", acct_status_type))

    if acct_status_type == 2:
        attrs += build_attr(42, struct.pack("!I", random.randint(1000, 500000)))
        attrs += build_attr(43, struct.pack("!I", random.randint(1000, 500000)))

    attrs += build_attr(44, session_id)
    attrs += build_attr(45, struct.pack("!I", 2))

    if acct_status_type == 2:
        attrs += build_attr(46, struct.pack("!I", random.randint(60, 7200)))
        attrs += build_attr(49, struct.pack("!I", 1))

    attrs += build_attr(61, struct.pack("!I", 18))
    attrs += build_attr(52, struct.pack("!I", 0))
    attrs += build_attr(53, struct.pack("!I", 0))
    attrs += build_attr(55, struct.pack("!I", int(time.time())))

    V = VENDOR_3GPP
    attrs += build_vsa(V, 1, f"{profile.imsi_mcc_mnc}{imsi[6:]}".encode())
    attrs += build_vsa(V, 2, struct.pack("!I", random.randint(0, 0xFFFFFF)))
    attrs += build_vsa(V, 3, struct.pack("!I", 0))
    attrs += build_vsa(V, 5, profile.gprs_qos)
    attrs += build_vsa(V, 8, profile.sgsn_mcc_mnc.encode())
    attrs += build_vsa(V, 9, profile.ggsn_mcc_mnc.encode())
    attrs += build_vsa(V, 10, b"5")
    attrs += build_vsa(V, 12, b"0")
    attrs += build_vsa(V, 13, b"0000")
    attrs += build_vsa(V, 15, VSA_USER_LOCATION)
    attrs += build_vsa(V, 16, VSA_MS_TIMEZONE)
    attrs += build_vsa(V, 18, profile.rat_mcc_mnc.encode())
    attrs += build_vsa(V, 21, struct.pack("!B", 6))
    attrs += build_vsa(V, 22, VSA_SECONDARY_RAT)
    attrs += build_vsa(V, 23, struct.pack("!H", 0x2200))

    code = 4
    radius_length = 20 + len(attrs)
    header = struct.pack("!BBH", code, identifier, radius_length)
    authenticator = __import__("hashlib").md5(
        header + b"\x00" * 16 + bytes(attrs) + shared_secret
    ).digest()

    return header + authenticator + bytes(attrs)