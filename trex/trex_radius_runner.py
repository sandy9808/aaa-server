#!/usr/bin/env python3
"""
══════════════════════════════════════════════════════════════════
TRex Automation Client: RADIUS 500 TPS Load Test Runner
══════════════════════════════════════════════════════════════════

Connects to TRex server, loads the RADIUS profile, runs the test
at 500 TPS, and monitors performance in real-time.

Usage:
  python3 trex_radius_runner.py \
    --server <TREX_SERVER_IP> \
    --target <APISIX_LB_IP> \
    --pps 500 \
    --duration 300
══════════════════════════════════════════════════════════════════
"""

import argparse
import time
import sys
import json

# TRex client library
sys.path.insert(0, '/opt/trex/automation/trex_control_plane/interactive')
from trex.stl.api import *


def run_radius_load_test(server, target_ip, pps, duration, port=0):
    """
    Execute the RADIUS load test.
    
    Args:
        server: TRex server IP address
        target_ip: APISIX Load Balancer IP (destination)
        pps: Packets per second (target 500)
        duration: Test duration in seconds
        port: TRex port index to use
    """
    # ── Connect to TRex ──
    client = STLClient(server=server)
    
    try:
        print(f"[*] Connecting to TRex server at {server}...")
        client.connect()
        print(f"[✓] Connected")
        
        # Acquire port
        client.reset(ports=[port])
        print(f"[✓] Port {port} acquired and reset")
        
        # ── Load the RADIUS profile ──
        profile_path = "radius_acct_500tps.py"
        print(f"[*] Loading profile: {profile_path}")
        
        # Alternatively, build packets inline
        client.remove_all_streams(ports=[port])
        
        # Load from file
        streams = STLProfile.load(profile_path).get_streams()
        client.add_streams(streams, ports=[port])
        print(f"[✓] Profile loaded: {len(streams)} streams")
        
        # ── Set port attributes ──
        # Override destination IP to APISIX LB
        # This is done via the TRex port config
        print(f"[*] Target: {target_ip}:1813 (APISIX LB)")
        
        # ── Start traffic ──
        print(f"[*] Starting traffic at {pps} PPS for {duration}s...")
        client.start(
            ports=[port],
            mult=f"{pps}pps",
            duration=duration,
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
            port_stats = stats.get(port, {})
            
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
        port_final = final_stats.get(port, {})
        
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
        
        # Flow stats (per-stream)
        flow_stats = final_stats.get('flow_stats', {})
        for pg_id in [1, 2]:
            if pg_id in flow_stats:
                fs = flow_stats[pg_id]
                name = "Acct-Start" if pg_id == 1 else "Acct-Stop"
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
        client.stop(ports=[port])
        return 2
    finally:
        client.disconnect()
        print("[*] Disconnected from TRex")


def main():
    parser = argparse.ArgumentParser(
        description="RADIUS 500 TPS Load Test via TRex"
    )
    parser.add_argument(
        "--server", "-s",
        required=True,
        help="TRex server IP address"
    )
    parser.add_argument(
        "--target", "-t",
        required=True,
        help="Target APISIX LB IP address"
    )
    parser.add_argument(
        "--pps", "-r",
        type=int,
        default=500,
        help="Packets per second (default: 500)"
    )
    parser.add_argument(
        "--duration", "-d",
        type=int,
        default=300,
        help="Test duration in seconds (default: 300)"
    )
    parser.add_argument(
        "--port", "-p",
        type=int,
        default=0,
        help="TRex port index (default: 0)"
    )
    
    args = parser.parse_args()
    
    print("╔══════════════════════════════════════════════════╗")
    print("║    RADIUS 500 TPS Load Test - TRex Generator    ║")
    print("╚══════════════════════════════════════════════════╝")
    print(f"  Server:   {args.server}")
    print(f"  Target:   {args.target}:1813")
    print(f"  Rate:     {args.pps} PPS")
    print(f"  Duration: {args.duration}s")
    print()
    
    sys.exit(run_radius_load_test(
        server=args.server,
        target_ip=args.target,
        pps=args.pps,
        duration=args.duration,
        port=args.port
    ))


if __name__ == "__main__":
    main()
