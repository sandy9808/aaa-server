#!/usr/bin/env python3
"""
══════════════════════════════════════════════════════════════════
TRex Stateless Profile: RADIUS Accounting Request Generator
══════════════════════════════════════════════════════════════════

Generates 500 TPS of realistic RADIUS Accounting-Request packets
(Code 4) on UDP port 1813, matching production IoT traffic from
the analyzed PCAP captures.

Packet structure (from pcap analysis):
  - RADIUS Code: 4 (Accounting-Request)
  - Avg size: ~562 bytes (matching production)
  - Status Types: Start (50%) and Stop (50%)
  - Vendor-Specific Attributes (Vendor ID: 0x000028af)
  - User-Name format: 91XXXXXXXXXXX@<APN>
  - NAS-Identifier: PGW
  - Called-Station-Id: OLA.Electric / TEST.APN.WBIOT
  - Calling-Station-Id: 91XXXXXXXXXXX (IMSI)

Usage:
  1. Copy this file to TRex server: /opt/trex/stl/
  2. Start TRex:    sudo ./t-rex-64 -i -c 2
  3. Run console:   ./trex-console
  4. Load profile:  start -f radius_acct_500tps.py -p 0 -m 500pps
  5. Monitor:       tui
══════════════════════════════════════════════════════════════════
"""

import struct
import os
import hashlib

# TRex imports
from trex_stl_lib.api import *


def build_radius_accounting_request(
    user_name=b"915753082327790@OLA.Electric",
    nas_id=b"PGW",
    called_station=b"OLA.Electric",
    calling_station=b"915753082327790",
    acct_status_type=1,  # 1=Start, 2=Stop
    session_id=b"240502000310EEEE001033310000000C01"
):
    """
    Build a raw RADIUS Accounting-Request (Code=4) payload
    matching the exact attribute structure from production PCAPs.
    """
    attrs = bytearray()

    # ── Standard RADIUS Attributes ──

    # 1: User-Name
    attrs += build_attr(1, user_name)

    # 95: 3GPP-IMSI-MCC-MNC (vendor-specific-like, raw)
    imsi_val = bytes.fromhex("240502000310eeee0010197600000c01")
    attrs += build_attr(95, imsi_val)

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
        # 42: Acct-Input-Octets
        attrs += build_attr(42, struct.pack("!I", 0x00003511))
        # 43: Acct-Output-Octets
        attrs += build_attr(43, struct.pack("!I", 0x0000431b))

    # 44: Acct-Session-Id
    attrs += build_attr(44, session_id)

    # 45: Acct-Authentic = RADIUS (2)
    attrs += build_attr(45, struct.pack("!I", 2))

    if acct_status_type == 2:  # Stop
        # 46: Acct-Session-Time
        attrs += build_attr(46, struct.pack("!I", 67))
        # 49: Acct-Terminate-Cause = User-Request (1)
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

    # VSA 1: IMSI
    attrs += build_vsa(vendor_id, 1, b"405874706009970")
    # VSA 2: Charging-ID
    attrs += build_vsa(vendor_id, 2, struct.pack("!I", 0x003f47ca))
    # VSA 3: PDP-Type
    attrs += build_vsa(vendor_id, 3, struct.pack("!I", 0))
    # VSA 5: Charging-Characteristics
    attrs += build_vsa(vendor_id, 5, b"08-009000CCC_VF_GPRS_PRE")
    # VSA 8: SGSN-MCC-MNC
    attrs += build_vsa(vendor_id, 8, b"405874")
    # VSA 9: GGSN-MCC-MNC
    attrs += build_vsa(vendor_id, 9, b"405873")
    # VSA 10: NSAPI
    attrs += build_vsa(vendor_id, 10, b"5")
    # VSA 12: Selection-Mode
    attrs += build_vsa(vendor_id, 12, b"0")
    # VSA 13: Charging-Chars
    attrs += build_vsa(vendor_id, 13, b"0000")
    # VSA 15: SGSN-Address
    attrs += build_vsa(vendor_id, 15,
                       bytes.fromhex("240502000310eeee001033310000"))
    # VSA 16: GGSN-Address
    attrs += build_vsa(vendor_id, 16,
                       bytes.fromhex("240502000350eeee001033310000"))
    # VSA 18: IMEI
    attrs += build_vsa(vendor_id, 18, b"405874")
    # VSA 21: RAT-Type = EUTRAN (6)
    attrs += build_vsa(vendor_id, 21, struct.pack("!B", 6))
    # VSA 22: User-Location-Info
    attrs += build_vsa(vendor_id, 22,
                       bytes.fromhex("82044578002a0445780011ab23"))
    # VSA 23: MS-Timezone
    attrs += build_vsa(vendor_id, 23, struct.pack("!H", 0x2200))

    # ── Build RADIUS header ──
    code = 4  # Accounting-Request
    identifier = 0x42
    authenticator = os.urandom(16)  # Random 16-byte authenticator

    radius_length = 20 + len(attrs)  # 1+1+2+16 + attributes
    header = struct.pack("!BBH", code, identifier, radius_length)
    header += authenticator

    return header + bytes(attrs)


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


class STLS1(object):
    """TRex Stateless profile for RADIUS Accounting load generation."""

    def get_streams(self, tunables, **kwargs):
        # ── Build two packet templates: Start and Stop ──
        radius_start = build_radius_accounting_request(
            acct_status_type=1,
            user_name=b"915753082327790@OLA.Electric",
            session_id=b"240502000310EEEE001033310000000C0107E8053C"
        )
        radius_stop = build_radius_accounting_request(
            acct_status_type=2,
            user_name=b"915753082327790@OLA.Electric",
            session_id=b"240502000350EEEE0010333100000001003F47CA"
        )

        # ── Ethernet/IPv6/UDP + RADIUS payload (Start) ──
        pkt_start = (
            Ether() /
            IPv6(
                src="fd00::1",
                dst="fd00::2"   # APISIX LB IPv6 (set via tunables or edit)
            ) /
            UDP(
                sport=1813,
                dport=1813
            ) /
            Raw(load=radius_start)
        )

        # ── Ethernet/IPv6/UDP + RADIUS payload (Stop) ──
        pkt_stop = (
            Ether() /
            IPv6(
                src="fd00::1",
                dst="fd00::2"
            ) /
            UDP(
                sport=1813,
                dport=1813
            ) /
            Raw(load=radius_stop)
        )

        # ── Field Engine: Randomize source IPv6, source port, RADIUS ID ──
        # IPv6 src is 16 bytes starting at Ether(14) + IPv6 src offset(8) = byte 22
        # We randomize the last 4 bytes of the source IPv6 (bytes 34-37)
        ipv6_src_offset = 22  # Start of IPv6 src address in packet
        ipv6_src_last4 = ipv6_src_offset + 12  # Last 4 bytes of 16-byte src addr

        # UDP header offset in IPv6: Ether(14) + IPv6 header(40) = 54
        udp_sport_offset = 54  # UDP source port offset

        # RADIUS Identifier: Ether(14) + IPv6(40) + UDP(8) + 1 = 63
        radius_id_offset = 63

        vm_start = STLScVmRaw([
            # Randomize last 4 bytes of source IPv6 (simulate many NAS devices)
            STLVmFlowVar(
                name="src_ip6_suffix",
                min_value=1,
                max_value=0x00FFFFFE,
                size=4,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="src_ip6_suffix",
                pkt_offset=ipv6_src_last4
            ),
            # Randomize source UDP port
            STLVmFlowVar(
                name="src_port",
                min_value=1024,
                max_value=65535,
                size=2,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="src_port",
                pkt_offset=udp_sport_offset
            ),
            # Randomize RADIUS Identifier
            STLVmFlowVar(
                name="radius_id",
                min_value=0,
                max_value=255,
                size=1,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="radius_id",
                pkt_offset=radius_id_offset
            ),
        ])

        vm_stop = STLScVmRaw([
            STLVmFlowVar(
                name="src_ip6_suffix",
                min_value=1,
                max_value=0x00FFFFFE,
                size=4,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="src_ip6_suffix",
                pkt_offset=ipv6_src_last4
            ),
            STLVmFlowVar(
                name="src_port",
                min_value=1024,
                max_value=65535,
                size=2,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="src_port",
                pkt_offset=udp_sport_offset
            ),
            STLVmFlowVar(
                name="radius_id",
                min_value=0,
                max_value=255,
                size=1,
                op="random"
            ),
            STLVmWrFlowVar(
                fv_name="radius_id",
                pkt_offset=radius_id_offset
            ),
        ])

        # ── Streams: 50% Start + 50% Stop = 500 TPS total ──
        # Use STLTXCont for continuous generation
        # Rate is controlled at start time: start -f <file> -m 500pps
        stream_start = STLStream(
            name="radius_acct_start",
            packet=STLPktBuilder(pkt=pkt_start, vm=vm_start),
            mode=STLTXCont(pps=250),  # 250 Start/sec
            flow_stats=STLFlowStats(pg_id=1)
        )

        stream_stop = STLStream(
            name="radius_acct_stop",
            packet=STLPktBuilder(pkt=pkt_stop, vm=vm_stop),
            mode=STLTXCont(pps=250),  # 250 Stop/sec
            flow_stats=STLFlowStats(pg_id=2)
        )

        return [stream_start, stream_stop]


def register():
    """Register the profile with TRex."""
    return STLS1()
