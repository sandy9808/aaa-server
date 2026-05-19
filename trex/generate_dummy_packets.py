#!/usr/bin/env python3
"""
==================================================================
Dynamic RADIUS Packet Generator (PCAP & Visual Report)
==================================================================
This script dynamically generates any user-specified count of
production-realistic RADIUS Accounting-Request packets.

It outputs:
1. A highly detailed, human-readable visual breakdown (.txt)
2. A standard Wireshark-compatible binary capture file (.pcap)

Both outputs perfectly mirror the exact packet construction and 
attribute logic from `trex_radius_runner.py`.
==================================================================
"""

import os
import sys
import time
import struct
import argparse
import hashlib

# Import scapy for packet construction & PCAP writing
try:
    from scapy.all import Ether, Dot1Q, IPv6, UDP, Raw, wrpcap
except ImportError:
    print("[!] Scapy is required. Please install it using: pip install scapy")
    sys.exit(1)

# RADIUS Attribute Maps for Human-Readable Printing
ATTR_NAMES = {
    1: "User-Name",
    6: "Service-Type",
    7: "Framed-Protocol",
    8: "Framed-IP-Address",
    30: "Called-Station-Id",
    31: "Calling-Station-Id",
    32: "NAS-Identifier",
    40: "Acct-Status-Type",
    42: "Acct-Input-Octets",
    43: "Acct-Output-Octets",
    44: "Acct-Session-Id",
    45: "Acct-Authentic",
    46: "Acct-Session-Time",
    49: "Acct-Terminate-Cause",
    52: "Acct-Input-Gigawords",
    53: "Acct-Output-Gigawords",
    55: "Event-Timestamp",
    61: "NAS-Port-Type",
    95: "NAS-IPv6-Address",
}

VSA_NAMES = {
    1: "3GPP-IMSI",
    2: "3GPP-Charging-ID",
    3: "3GPP-PDP-Type",
    5: "3GPP-GPRS-Negotiated-QoS-Profile",
    8: "3GPP-SGSN-MCC-MNC",
    9: "3GPP-GGSN-MCC-MNC",
    10: "3GPP-IMSI-MCC-MNC",
    12: "3GPP-Charging-Characteristics",
    13: "3GPP-SGSN-IPv6-Address",
    15: "3GPP-User-Location-Info",
    16: "3GPP-MS-TimeZone",
    18: "3GPP-RAT-Type",
    21: "3GPP-Selection-Mode",
    22: "3GPP-Secondary-RAT-Usage-Report",
    23: "3GPP-Secondary-RAT-Type",
}

# ------------------------------------------------------------------
# Helper Functions
# ------------------------------------------------------------------
def build_attr(attr_type, value):
    if isinstance(value, str):
        value = value.encode()
    return struct.pack("BB", attr_type, 2 + len(value)) + value

def build_vsa(vendor_id, vsa_type, vsa_value):
    if isinstance(vsa_value, str):
        vsa_value = vsa_value.encode()
    vsa_sub = struct.pack("BB", vsa_type, 2 + len(vsa_value)) + vsa_value
    outer_len = 2 + 4 + len(vsa_sub)
    return struct.pack("BB", 26, outer_len) + struct.pack("!I", vendor_id) + vsa_sub

def generate_imsi(index):
    # Predictable distinct subscriber IMSIs
    return f"915753082327{790 + (index // 2)}"

def generate_session_id(index):
    # Predictable distinct Session IDs matching Stop/Start relationship
    # Start and Stop for the same session index will share this ID
    session_num = 50 + (index // 2)
    return f"240502000310EEEE001033310000000C0107E8{session_num:02X}"

def generate_framed_ip(index):
    # Predictable distinct Framed IP address in private 10.20.30.x range
    return struct.pack("BBBB", 10, 20, 30, 100 + (index // 2))

def format_hex_dump(data):
    """Generates a side-by-side hex and ASCII dump of raw packet bytes."""
    lines = []
    for i in range(0, len(data), 16):
        chunk = data[i:i+16]
        hex_part = " ".join(f"{b:02x}" for b in chunk)
        hex_part = hex_part.ljust(47)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"  {i:04x}   {hex_part}   |{ascii_part}|")
    return "\n".join(lines)

def parse_radius_attributes(attrs_bytes):
    """Parses raw RADIUS attributes into a detailed, readable string."""
    i = 0
    lines = []
    while i < len(attrs_bytes):
        if i + 2 > len(attrs_bytes):
            break
        attr_type, length = struct.unpack("BB", attrs_bytes[i:i+2])
        if length < 2 or i + length > len(attrs_bytes):
            lines.append(f"    [Malformed Attribute] Type={attr_type}, Length={length}")
            break
        value = attrs_bytes[i+2 : i+length]
        
        # Standard attributes parsing
        name = ATTR_NAMES.get(attr_type, f"Unknown-{attr_type}")
        if attr_type in [1, 30, 31, 32, 44]: # String fields
            try:
                parsed_val = value.decode('utf-8', errors='replace')
            except Exception:
                parsed_val = value.hex()
        elif attr_type in [6, 7, 40, 42, 43, 45, 46, 49, 52, 53, 55, 61]: # Integer fields
            if len(value) == 4:
                parsed_val = struct.unpack("!I", value)[0]
                # Map specific enum values for readability
                if attr_type == 40:
                    status_map = {1: "1 (Start)", 2: "2 (Stop)", 3: "3 (Interim-Update)"}
                    parsed_val = status_map.get(parsed_val, parsed_val)
                elif attr_type == 6:
                    parsed_val = f"{parsed_val} (Framed)" if parsed_val == 2 else parsed_val
                elif attr_type == 7:
                    parsed_val = f"{parsed_val} (GPRS)" if parsed_val == 7 else parsed_val
                elif attr_type == 61:
                    parsed_val = f"{parsed_val} (Wireless)" if parsed_val == 18 else parsed_val
            elif len(value) == 1:
                parsed_val = struct.unpack("!B", value)[0]
            else:
                parsed_val = value.hex()
        elif attr_type == 8: # IPv4 address
            if len(value) == 4:
                parsed_val = ".".join(str(b) for b in value)
            else:
                parsed_val = value.hex()
        elif attr_type == 95: # NAS-IPv6-Address / Raw hex
            parsed_val = ":".join(f"{value[x:x+2].hex()}" for x in range(0, len(value), 2))
        elif attr_type == 26: # Vendor-Specific Attribute
            if len(value) >= 6:
                vendor_id = struct.unpack("!I", value[0:4])[0]
                v_type, v_len = struct.unpack("BB", value[4:6])
                v_val = value[6:6 + (v_len - 2)]
                v_name = VSA_NAMES.get(v_type, f"Subtype-{v_type}")
                
                # Check value format
                if v_type in [1, 5, 8, 9, 12, 13, 18]: # Text
                    try:
                        v_val_str = v_val.decode('utf-8', errors='replace')
                    except Exception:
                        v_val_str = v_val.hex()
                elif len(v_val) == 4:
                    v_val_str = f"Int: {struct.unpack('!I', v_val)[0]} (Hex: 0x{v_val.hex()})"
                elif len(v_val) == 2:
                    v_val_str = f"Int: {struct.unpack('!H', v_val)[0]} (Hex: 0x{v_val.hex()})"
                elif len(v_val) == 1:
                    v_val_str = f"Int: {struct.unpack('!B', v_val)[0]} (Hex: 0x{v_val.hex()})"
                else:
                    v_val_str = f"Hex: {v_val.hex()}"
                
                parsed_val = f"Vendor-ID={vendor_id} (3GPP), {v_name} ({v_type}) = {v_val_str}"
            else:
                parsed_val = f"Raw VSA Hex: {value.hex()}"
        else:
            parsed_val = f"Hex: {value.hex()}"
            
        lines.append(f"    - {name:22s} (Type {attr_type:2d}, Len {length:2d}): {parsed_val}")
        i += length
    return "\n".join(lines)

# ------------------------------------------------------------------
# Main Packet Generation & Representation Logic
# ------------------------------------------------------------------
def build_dummy_packet(index, shared_secret_bytes):
    # Network Layer Setup
    src_mac = "88:e9:a4:59:8b:e4"
    dst_mac = "00:22:bd:f8:19:ff"
    vlan_id = 392
    
    # Mirroring the exact 4-stream cycle from trex_radius_runner.py:
    # index % 4 = 0: OLA.Electric Start
    # index % 4 = 1: OLA.Electric Stop
    # index % 4 = 2: Ather.Motors Start
    # index % 4 = 3: Ather.Motors Stop
    stream_idx = index % 4
    if stream_idx == 0:
        called_station = "OLA.Electric"
        acct_status_type = 1
    elif stream_idx == 1:
        called_station = "OLA.Electric"
        acct_status_type = 2
    elif stream_idx == 2:
        called_station = "Ather.Motors"
        acct_status_type = 1
    else: # stream_idx == 3
        called_station = "Ather.Motors"
        acct_status_type = 2
        
    status_label = "Start" if acct_status_type == 1 else "Stop"
    
    # Incremental Source IP based on distinct client indices (cycling through 500 max)
    client_num = (index // 4) + 1
    src_ip = f"2405:200:5f02:b392:200::{client_num:02x}"
    target_ip = "2405:200:5f02:a392:cafe::7"
    
    # UDP ephemeral source port
    src_port = 20000 + (index // 4)
    dst_port = 1813 # RADIUS Accounting Port
    
    # RADIUS Data
    imsi = generate_imsi(index)
    user_name = f"{imsi}@{called_station}"
    calling_station = imsi
    session_id = generate_session_id(index)
    framed_ip = generate_framed_ip(index)
    
    # Build attributes
    attrs = bytearray()
    attrs += build_attr(1, user_name)                                # User-Name
    attrs += build_attr(95, bytes.fromhex("240502000310eeee0010197600000c01")) # NAS-IPv6
    attrs += build_attr(32, b"PGW")                                  # NAS-Identifier
    attrs += build_attr(6, struct.pack("!I", 2))                     # Service-Type = Framed
    attrs += build_attr(7, struct.pack("!I", 7))                     # Framed-Protocol = GPRS
    attrs += build_attr(8, framed_ip)                                # Framed-IP-Address
    attrs += build_attr(30, called_station)                          # Called-Station-Id
    attrs += build_attr(31, calling_station)                         # Calling-Station-Id
    attrs += build_attr(40, struct.pack("!I", acct_status_type))     # Acct-Status-Type
    
    if acct_status_type == 2:  # Stop record counters
        attrs += build_attr(42, struct.pack("!I", 15000 + index * 100)) # Input-Octets
        attrs += build_attr(43, struct.pack("!I", 25000 + index * 100)) # Output-Octets
        
    attrs += build_attr(44, session_id)                              # Acct-Session-Id
    attrs += build_attr(45, struct.pack("!I", 2))                    # Acct-Authentic = Local
    
    if acct_status_type == 2:  # Stop record time & cause
        attrs += build_attr(46, struct.pack("!I", 120 + index))       # Session-Time (seconds)
        attrs += build_attr(49, struct.pack("!I", 1))                 # Terminate-Cause = User-Request
        
    attrs += build_attr(61, struct.pack("!I", 18))                   # NAS-Port-Type = Wireless
    attrs += build_attr(52, struct.pack("!I", 0))                    # Acct-Input-Gigawords
    attrs += build_attr(53, struct.pack("!I", 0))                    # Acct-Output-Gigawords
    attrs += build_attr(55, struct.pack("!I", 1779220000 + index))  # Event-Timestamp
    
    # VSAs
    V = 0x000028AF
    attrs += build_vsa(V, 1, f"405874{imsi[6:]}".encode())          # 3GPP-IMSI
    attrs += build_vsa(V, 2, struct.pack("!I", 0x3F47CA + index))    # Charging-ID
    attrs += build_vsa(V, 3, struct.pack("!I", 0))                    # PDP-Type
    attrs += build_vsa(V, 5, b"08-009000CCC_VF_GPRS_PRE")            # GPRS QoS
    attrs += build_vsa(V, 8, b"405874")                              # SGSN-MCC-MNC
    attrs += build_vsa(V, 9, b"405873")                              # GGSN-MCC-MNC
    attrs += build_vsa(V, 10, b"5")
    attrs += build_vsa(V, 12, b"0")
    attrs += build_vsa(V, 13, b"0000")
    attrs += build_vsa(V, 15, bytes.fromhex("240502000310eeee001033310000"))
    attrs += build_vsa(V, 16, bytes.fromhex("240502000350eeee001033310000"))
    attrs += build_vsa(V, 18, b"405874")
    attrs += build_vsa(V, 21, struct.pack("!B", 6))
    attrs += build_vsa(V, 22, bytes.fromhex("82044578002a0445780011ab23"))
    attrs += build_vsa(V, 23, struct.pack("!H", 0x2200))
    
    # RADIUS Header Assembly
    code = 4  # Accounting-Request
    identifier = (0x40 + index) % 256
    radius_length = 20 + len(attrs)
    zero_auth = b'\x00' * 16
    header = struct.pack("!BBH", code, identifier, radius_length)
    authenticator = hashlib.md5(
        header + zero_auth + bytes(attrs) + shared_secret_bytes
    ).digest()
    
    radius_payload = header + authenticator + bytes(attrs)
    
    # Scapy Packet Construction
    pkt = (
        Ether(src=src_mac, dst=dst_mac) /
        Dot1Q(vlan=vlan_id) /
        IPv6(src=src_ip, dst=target_ip) /
        UDP(sport=src_port, dport=dst_port) /
        Raw(load=radius_payload)
    )
    
    # Serialize Scapy packet to raw bytes
    raw_packet_bytes = bytes(pkt)
    
    # Create the detailed visual report block
    report = []
    report.append("=" * 80)
    report.append(f" PACKET #{index + 1} | APN: {called_station:14s} | TYPE: {status_label:5s} ")
    report.append("=" * 80)
    
    report.append("\n[ LAYER 2 : Ethernet ]")
    report.append(f"  Source MAC      : {src_mac}")
    report.append(f"  Destination MAC : {dst_mac}")
    report.append(f"  EtherType       : 0x8100 (802.1Q VLAN Tagged)")
    
    report.append("\n[ LAYER 2.5 : 802.1Q Dot1Q VLAN ]")
    report.append(f"  VLAN ID         : {vlan_id}")
    report.append(f"  Priority (PCP)  : 0")
    report.append(f"  CFI / DEI       : 0")
    report.append(f"  Encapsulated Type: 0x86dd (IPv6)")
    
    report.append("\n[ LAYER 3 : IPv6 Header ]")
    report.append(f"  Source IP       : {src_ip}")
    report.append(f"  Destination IP  : {target_ip}")
    report.append(f"  Traffic Class   : 0x00")
    report.append(f"  Flow Label      : 0x00000")
    report.append(f"  Payload Length  : {len(raw_packet_bytes) - 58} bytes")
    report.append(f"  Next Header     : 17 (UDP)")
    report.append(f"  Hop Limit       : 64")
    
    report.append("\n[ LAYER 4 : UDP Header ]")
    report.append(f"  Source Port      : {src_port}")
    report.append(f"  Destination Port : {dst_port} (RADIUS Accounting)")
    report.append(f"  Length           : {len(radius_payload) + 8} bytes")
    report.append(f"  Checksum         : [Auto-Calculated by NIC Hardware]")
    
    report.append("\n[ LAYER 5 : RADIUS Protocol Header ]")
    report.append(f"  RADIUS Code     : {code} (Accounting-Request)")
    report.append(f"  Identifier (ID) : 0x{identifier:02x} ({identifier})")
    report.append(f"  RADIUS Length   : {radius_length} bytes")
    report.append(f"  Authenticator   : {authenticator.hex()}")
    report.append(f"                    (MD5 hash over Code+ID+Length+16Zeros+Attributes+Secret)")
    
    report.append("\n[ RADIUS ATTRIBUTES & VALUES ]")
    report.append(parse_radius_attributes(bytes(attrs)))
    
    report.append("\n[ RAW PACKET HEX DUMP (Ethernet Frame - Total Size: {} bytes) ]".format(len(raw_packet_bytes)))
    report.append(format_hex_dump(raw_packet_bytes))
    report.append("\n" + "_" * 80 + "\n")
    
    return "\n".join(report), pkt

# ------------------------------------------------------------------
# Entry Point
# ------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Dynamic Production-Realistic RADIUS Packet Generator (Visual & Binary PCAP outputs)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("--count", "-c", type=int, default=10,
                        help="Number of packets to generate")
    parser.add_argument("--secret", "-s", default="testing123",
                        help="RADIUS shared secret")
    parser.add_argument("--txt-out", "-o", default="dummy_packets.txt",
                        help="Filename for visual text report output")
    parser.add_argument("--pcap-out", "-p", default="dummy_packets.pcap",
                        help="Filename for binary PCAP capture output")
    
    args = parser.parse_args()
    
    target_dir = os.path.dirname(os.path.abspath(__file__))
    txt_path = os.path.join(target_dir, args.txt_out)
    pcap_path = os.path.join(target_dir, args.pcap_out)
    
    print("=========================================================")
    print(f"   Generating {args.count} production-realistic dummy packets...   ")
    print("=========================================================")
    
    report_contents = []
    report_contents.append("=================================================================================")
    report_contents.append(f"          PRODUCTION-REALISTIC DUMMY RADIUS PACKETS ({args.count} SAMPLES)")
    report_contents.append("=================================================================================")
    report_contents.append(f"Generated at: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    report_contents.append(f"Shared Secret: {args.secret}")
    report_contents.append("Pattern Cycle: 4-stream distribution (OLA Start/Stop, Ather Start/Stop)")
    report_contents.append("=" * 81 + "\n\n")
    
    scapy_packets = []
    secret_bytes = args.secret.encode()
    
    for idx in range(args.count):
        packet_report, scapy_pkt = build_dummy_packet(idx, secret_bytes)
        report_contents.append(packet_report)
        scapy_packets.append(scapy_pkt)
        
        # Human readable summary console logs
        called_station = "OLA.Electric" if idx % 4 in [0, 1] else "Ather.Motors"
        status_label = "Start" if idx % 2 == 0 else "Stop"
        src_port = 20000 + (idx // 4)
        print(f" [+] Generated Packet #{idx+1:03d} | APN: {called_station:12s} | Type: {status_label:5s} | Src Port: {src_port}")
        
    full_report = "\n".join(report_contents)
    
    # Save visual text report
    with open(txt_path, "w") as f:
        f.write(full_report)
        
    # Save standard binary PCAP using Scapy's wrpcap
    wrpcap(pcap_path, scapy_packets)
        
    print("=========================================================")
    print(f"[✓] Successfully generated {args.count} dummy packets!")
    print(f"[✓] Saved visual report to : {txt_path}")
    print(f"[✓] Saved binary PCAP to      : {pcap_path}")
    print("=========================================================")

if __name__ == "__main__":
    main()
