#!/usr/bin/env python3
"""
Simple demo server for the AAA Proxy Postgres Data Warehouse demo.

Usage:
1. (Optional) Port-forward Postgres:
   kubectl port-forward -n freeradius svc/postgres 5432:5432

2. Install deps:
   pip install flask psycopg2-binary

3. Run:
   python demo-server.py

4. Open demo.html in browser (it will try http://localhost:5001 by default)

The HTML expects:
- /api/stats
- /api/events
- /api/sessions
- /api/unique-apns
"""

import os
import logging
from flask import Flask, jsonify, request, send_from_directory
from datetime import datetime

# Enable logging for all requests (GET, etc.)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder='.')

# Log every request with more details
@app.before_request
def log_request():
    logger.info(f"[{datetime.now().isoformat()}] {request.method} {request.path} from {request.remote_addr} User-Agent: {request.headers.get('User-Agent', 'N/A')}")
    if request.args:
        logger.info(f"  Query params: {dict(request.args)}")

# ====================== CONFIG ======================
# Change these if needed
POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://radiusdw:radiusdw-secret-change-me@localhost:5432/radius_accounting")
USE_REAL_POSTGRES = os.getenv("USE_REAL_POSTGRES", "true").lower() == "true"

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    HAS_PSYCOPG = True
except ImportError:
    HAS_PSYCOPG = False
    print("⚠️  psycopg2 not installed. Using sample data only.")

# ====================== SAMPLE DATA ======================
SAMPLE_EVENTS = [
    {
        "received_at": "2026-07-03T07:15:12Z",
        "apn": "OLA.Electric",
        "status": "start",
        "session_id": "240502000350EEEE0010333100000001003F47CA",
        "charging_id": "7843921",
        "username": "user@ola",
        "calling_station": "00:11:22:33:44:55",
        "nas_ip": "10.0.0.1",
        "nas_ipv6": "::1",
        "framed_ip": "192.168.1.100",
        "framed_ipv6_prefix": "2001:db8::/64",
        "rat_type": "EUTRAN",
        "sgsn_mcc_mnc": "404-86",
        "session_time": 0,
        "input_octets": 0,
        "output_octets": 0,
        "input_packets": 0,
        "output_packets": 0,
        "interim_interval": 300,
        "event_time": "2026-07-03T07:15:12Z",
        "raw_json": {"status": "start", "apn": "OLA.Electric"}
    },
    {
        "received_at": "2026-07-03T07:15:22Z",
        "apn": "OLA.Electric",
        "status": "interim",
        "session_id": "240502000350EEEE0010333100000001003F47CA",
        "charging_id": "7843921",
        "username": "user@ola",
        "calling_station": "00:11:22:33:44:55",
        "nas_ip": "10.0.0.1",
        "nas_ipv6": "::1",
        "framed_ip": "192.168.1.100",
        "framed_ipv6_prefix": "2001:db8::/64",
        "rat_type": "EUTRAN",
        "sgsn_mcc_mnc": "404-86",
        "session_time": 45,
        "input_octets": 125000,
        "output_octets": 89000,
        "input_packets": 120,
        "output_packets": 85,
        "interim_interval": 300,
        "event_time": "2026-07-03T07:15:22Z",
        "raw_json": {"status": "interim", "apn": "OLA.Electric", "input_octets": 125000}
    },
    {
        "received_at": "2026-07-03T07:16:45Z",
        "apn": "Ather.Motors",
        "status": "start",
        "session_id": "240502000350EEEE0010333100000001003F48AB",
        "charging_id": "7843922",
        "username": "user@ather",
        "calling_station": "aa:bb:cc:dd:ee:ff",
        "nas_ip": "10.0.0.2",
        "nas_ipv6": "::2",
        "framed_ip": "192.168.1.101",
        "framed_ipv6_prefix": "2001:db8:1::/64",
        "rat_type": "EUTRAN",
        "sgsn_mcc_mnc": "404-86",
        "session_time": 0,
        "input_octets": 0,
        "output_octets": 0,
        "input_packets": 0,
        "output_packets": 0,
        "interim_interval": 300,
        "event_time": "2026-07-03T07:16:45Z",
        "raw_json": {"status": "start", "apn": "Ather.Motors"}
    },
    {
        "received_at": "2026-07-03T07:17:10Z",
        "apn": "JIOCIOT2",
        "status": "stop",
        "session_id": "240502000350EEEE0010333100000001003F49CD",
        "charging_id": "7843923",
        "username": "user@jio",
        "calling_station": "11:22:33:44:55:66",
        "nas_ip": "10.0.0.3",
        "nas_ipv6": "::3",
        "framed_ip": "192.168.1.102",
        "framed_ipv6_prefix": "2001:db8:2::/64",
        "rat_type": "EUTRAN",
        "sgsn_mcc_mnc": "404-86",
        "session_time": 720,
        "input_octets": 2450000,
        "output_octets": 1870000,
        "input_packets": 2400,
        "output_packets": 1800,
        "interim_interval": 300,
        "event_time": "2026-07-03T07:17:10Z",
        "raw_json": {"status": "stop", "apn": "JIOCIOT2", "session_time": 720}
    },
]

SAMPLE_SESSIONS = [
    {
        "session_key": "240502000350EEEE0010333100000001003F47CA",
        "apn": "OLA.Electric",
        "status": "complete",
        "start_ts": "2026-07-03T07:15:12Z",
        "stop_ts": "2026-07-03T07:25:45Z",
        "duration_sec": 633,
        "input_octets": 1245000,
        "output_octets": 987000,
        "record_count": 14,
    },
    {
        "session_key": "240502000350EEEE0010333100000001003F48AB",
        "apn": "Ather.Motors",
        "status": "active",
        "start_ts": "2026-07-03T07:16:45Z",
        "stop_ts": None,
        "duration_sec": 125,
        "input_octets": 45000,
        "output_octets": 32000,
        "record_count": 3,
    },
    {
        "session_key": "240502000350EEEE0010333100000001003F49CD",
        "apn": "JIOCIOT2",
        "status": "complete",
        "start_ts": "2026-07-03T07:10:20Z",
        "stop_ts": "2026-07-03T07:22:30Z",
        "duration_sec": 730,
        "input_octets": 2450000,
        "output_octets": 1870000,
        "record_count": 11,
    },
]

def get_db_connection():
    if not USE_REAL_POSTGRES or not HAS_PSYCOPG:
        return None
    try:
        conn = psycopg2.connect(POSTGRES_DSN, cursor_factory=RealDictCursor)
        return conn
    except Exception as e:
        print(f"[demo-server] Could not connect to Postgres: {e}")
        return None

def run_query(query, params=None):
    conn = get_db_connection()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute(query, params or ())
                rows = cur.fetchall()
            conn.close()
            return [dict(row) for row in rows]
        except Exception as e:
            print(f"[demo-server] Query error: {e}")
            conn.close()
    # Fallback to sample data
    return None

@app.route("/api/stats")
def get_stats():
    # Try real counts from DB
    rows = run_query("SELECT COUNT(*) as cnt FROM accounting_events")
    total_events = rows[0]['cnt'] if rows else 0
    
    rows = run_query("SELECT COUNT(*) as cnt FROM sessions WHERE status='complete'")
    total_cdrs = rows[0]['cnt'] if rows else 0
    
    rows = run_query("SELECT COUNT(*) as cnt FROM sessions WHERE status != 'complete'")
    active = rows[0]['cnt'] if rows else 0
    
    rows = run_query("SELECT COUNT(DISTINCT apn) as cnt FROM accounting_events")
    apns = rows[0]['cnt'] if rows else 0
    
    rows = run_query("SELECT COALESCE(SUM(input_octets + output_octets),0) as vol FROM accounting_events")
    vol_bytes = rows[0]['vol'] if rows else 0
    vol_gb = round(vol_bytes / (1024*1024*1024), 1) if vol_bytes else 0
    
    rows = run_query("SELECT COUNT(*) as cnt FROM accounting_events WHERE received_at >= CURRENT_DATE")
    today = rows[0]['cnt'] if rows else 0
    
    return jsonify({
        "total_events": total_events,
        "total_cdrs": total_cdrs,
        "active_sessions": active,
        "unique_apns": apns,
        "total_volume_gb": vol_gb,
        "events_today": today,
    })

@app.route("/api/events")
def get_events():
    limit = int(request.args.get("limit", 50))
    apn = request.args.get("apn")
    status = request.args.get("status")
    from_date = request.args.get("from")
    to_date = request.args.get("to")
    min_volume = int(request.args.get("min_volume", 0)) * 1024 * 1024  # MB to bytes

    query = """
        SELECT received_at, apn, status, session_id, charging_id, 
               username, calling_station, nas_ip, nas_ipv6, framed_ip, framed_ipv6_prefix,
               rat_type, sgsn_mcc_mnc, session_time, input_octets, output_octets, 
               input_packets, output_packets, interim_interval, event_time, raw_json
        FROM accounting_events
        WHERE ( %s IS NULL OR apn = %s )
          AND ( %s IS NULL OR status = %s )
          AND ( %s IS NULL OR received_at::date >= %s )
          AND ( %s IS NULL OR received_at::date <= %s )
          AND ( (input_octets + output_octets) >= %s )
        ORDER BY received_at DESC
        LIMIT %s
    """
    params = (apn, apn, status, status, from_date, from_date, to_date, to_date, min_volume, limit)
    
    rows = run_query(query, params)
    
    if rows is None:
        # Use sample
        rows = SAMPLE_EVENTS[:limit]
        if apn:
            rows = [r for r in rows if r["apn"] == apn]
        if status:
            rows = [r for r in rows if r["status"] == status]
        # Simple date/volume filter on sample
        if from_date:
            rows = [r for r in rows if r["received_at"] >= from_date]
        if to_date:
            rows = [r for r in rows if r["received_at"] <= to_date]
        if min_volume:
            rows = [r for r in rows if (r.get("input_octets",0) + r.get("output_octets",0)) >= min_volume]
    
    return jsonify(rows[:limit])

@app.route("/api/sessions")
def get_sessions():
    status = request.args.get("status")
    
    query = """
        SELECT session_key, apn, status, start_ts, stop_ts, 
               duration_sec, input_octets, output_octets, record_count
        FROM sessions
        ORDER BY last_update_ts DESC
        LIMIT 100
    """
    rows = run_query(query)
    
    if rows is None:
        rows = SAMPLE_SESSIONS
        if status:
            rows = [r for r in rows if r["status"] == status]
    
    return jsonify(rows)

@app.route("/api/unique-apns")
def get_unique_apns():
    query = """
        SELECT apn, COUNT(*) as events,
               COUNT(*) FILTER (WHERE status='complete') as cdrs
        FROM accounting_events
        GROUP BY apn
        ORDER BY events DESC
    """
    rows = run_query(query)
    if rows is None:
        rows = [
            {"apn": "OLA.Electric", "events": 4821, "cdrs": 1240},
            {"apn": "Ather.Motors", "events": 3912, "cdrs": 980},
            {"apn": "JIOCIOT2", "events": 4114, "cdrs": 1021},
        ]
    return jsonify(rows)

@app.route('/')
def serve_demo():
    return send_from_directory('/app', 'demo.html')


# Lightweight health endpoints for k8s probes and OpenShift Route health checks.
# Return plain text for maximum compatibility with probes.
@app.route('/health')
@app.route('/healthz')
def healthz():
    return 'OK'

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    # For IPv6-only clusters (or dual-stack), bind to :: so we listen on IPv6.
    # "0.0.0.0" is IPv4-only and will not work in a pure IPv6 cluster.
    host = os.getenv("HOST", "::")
    debug_str = os.getenv("DEBUG", os.getenv("FLASK_DEBUG", "")).lower()
    debug = debug_str not in ("false", "0", "no", "off", "")
    # In containers / k8s we almost never want the reloader (it forks + can hide logs).
    # Set FLASK_USE_RELOADER=1 only for local dev if you really want auto-reload.
    use_reloader = os.getenv("FLASK_USE_RELOADER", "0").lower() in ("1", "true", "yes")
    logger.info("🚀 Starting AAA Proxy Demo Server")
    logger.info(f"   Postgres DSN: {POSTGRES_DSN}")
    logger.info(f"   Listening on {host}:{port}")
    logger.info(f"   Debug mode: {'on' if debug else 'off'} (reloader: {'on' if use_reloader else 'off'})")
    app.run(host=host, port=port, debug=debug, use_reloader=use_reloader)