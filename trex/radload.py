#!/usr/bin/env python3
"""
TRex RADIUS load test entry point for /opt/trex/v3.06 deployments.

Thin alias for trex_radius_runner.py — keeps the familiar radload.py name
on TRex hosts while sharing the same implementation and dependencies.

Usage:
  python3 radload.py --duration 300 --pps 500
  python3 radload.py --profile-file pcap_profile.json
"""

from trex_radius_runner import main

if __name__ == "__main__":
    main()