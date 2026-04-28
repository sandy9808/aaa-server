#!/bin/bash
# ══════════════════════════════════════════════════════════════
# RADIUS PCAP Replay via TRex
# ══════════════════════════════════════════════════════════════
#
# Alternative approach: Replay your actual PCAP captures
# through TRex to generate traffic matching exact production
# patterns. Use this when you want byte-exact replay.
#
# NOTE: PCAP replay does NOT support Field Engine (no IP/ID
# randomization). Use the Python profile for dynamic traffic.
# ══════════════════════════════════════════════════════════════

TREX_DIR="/opt/trex"
PCAP_FILE="${1:-/path/to/atp-42_23062022.pcap}"
TARGET_PPS="${2:-500}"
DURATION="${3:-300}"
PORT="${4:-0}"

echo "╔══════════════════════════════════════════════════╗"
echo "║    RADIUS PCAP Replay via TRex                  ║"
echo "╚══════════════════════════════════════════════════╝"
echo "  PCAP:     ${PCAP_FILE}"
echo "  Rate:     ${TARGET_PPS} PPS"
echo "  Duration: ${DURATION}s"
echo ""

# ── Method 1: Console-based replay ──
echo "=== Method 1: TRex Console Commands ==="
echo "Run these in trex-console:"
echo ""
echo "  # Simple replay at target rate"
echo "  start -f ${PCAP_FILE} --port ${PORT} -m ${TARGET_PPS}pps -d ${DURATION}"
echo ""
echo "  # With loop"
echo "  start -f ${PCAP_FILE} --port ${PORT} -m ${TARGET_PPS}pps -d ${DURATION} --force"
echo ""

# ── Method 2: Python API replay ──
echo "=== Method 2: Python API (server-side push) ==="
cat << 'PYEOF'
#!/usr/bin/env python3
"""Server-side PCAP push for large captures."""

import sys
sys.path.insert(0, '/opt/trex/automation/trex_control_plane/interactive')
from trex.stl.api import *

client = STLClient(server='::1')
client.connect()
client.reset(ports=[0])

# Push PCAP from server filesystem (supports large files)
client.push_pcap(
    pcap_file='/path/to/atp-42_23062022.pcap',
    ports=[0],
    speedup=1.0,        # 1.0 = original timing, >1 = faster
    count=0,            # 0 = infinite loop
    duration=300,       # Max duration
    ipg_usec=2000,      # Inter-packet gap: 2000μs = 500 PPS
    is_dual=False
)

# Monitor
import time
while client.is_traffic_active():
    stats = client.get_stats()
    tx = stats[0].get('tx_pps', 0)
    print(f"TX: {tx:.0f} PPS")
    time.sleep(2)

client.disconnect()
PYEOF

echo ""
echo "=== Computing inter-packet gap for 500 PPS ==="
echo "  IPG = 1,000,000 μs / 500 = 2,000 μs (2ms between packets)"
echo ""
echo "=== Filter PCAP (Accounting-Requests only) ==="
echo "  # Use tcpdump to filter only Accounting-Requests before replay:"
echo "  tcpdump -r ${PCAP_FILE} -w filtered.pcap 'udp dst port 1813'"
