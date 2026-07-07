#!/usr/bin/env python3
"""
Simple server for the AAA Proxy Postgres Data Warehouse.

Usage:
1. (Optional) Port-forward Postgres:
   kubectl port-forward -n freeradius svc/postgres 5432:5432

2. Install deps:
   pip install flask psycopg2-binary

3. Run:
   python dashboard-server.py

4. Open dashboard.html in browser (it will try http://localhost:5001 by default)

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

# No sample data - always use real DB or empty results for realtime view.

def get_db_connection():
    if not USE_REAL_POSTGRES or not HAS_PSYCOPG:
        logger.info(f"[DB POLL] USE_REAL_POSTGRES={USE_REAL_POSTGRES} or no psycopg2, skipping DB")
        return None
    try:
        conn = psycopg2.connect(POSTGRES_DSN, cursor_factory=RealDictCursor)
        logger.info(f"[DB POLL] Connected to Postgres successfully")
        return conn
    except Exception as e:
        logger.error(f"[DB POLL] Could not connect to Postgres: {e}")
        return None

def run_query(query, params=None):
    logger.info(f"[DB POLL] Running query: {query[:100]}...")
    conn = get_db_connection()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute(query, params or ())
                rows = cur.fetchall()
            conn.close()
            logger.info(f"[DB POLL] Query returned {len(rows)} rows")
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"[DB POLL] Query error: {e}")
            conn.close()
    return None

@app.route("/api/stats")
def get_stats():
    logger.info("[DB POLL] /api/stats called - polling Postgres")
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
    
    logger.info(f"[DB POLL] /api/stats results: events={total_events}, cdrs={total_cdrs}, active={active}, apns={apns}, volume_gb={vol_gb}, today={today}")
    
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
    logger.info("[DB POLL] /api/events called")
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
        rows = []
    
    logger.info(f"[DB POLL] /api/events returned {len(rows)} rows (limit={limit})")
    return jsonify(rows[:limit])

@app.route("/api/sessions")
def get_sessions():
    logger.info("[DB POLL] /api/sessions called")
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
        rows = []
    
    logger.info(f"[DB POLL] /api/sessions returned {len(rows)} rows")
    return jsonify(rows)

@app.route("/api/unique-apns")
def get_unique_apns():
    logger.info("[DB POLL] /api/unique-apns called")
    query = """
        SELECT apn, COUNT(*) as events,
               COUNT(*) FILTER (WHERE status='complete') as cdrs
        FROM accounting_events
        GROUP BY apn
        ORDER BY events DESC
    """
    rows = run_query(query)
    if rows is None:
        rows = []
    logger.info(f"[DB POLL] /api/unique-apns returned {len(rows)} rows")
    return jsonify(rows)

@app.route("/api/unique-calling")
def get_unique_calling():
    logger.info("[DB POLL] /api/unique-calling called")
    query = """
        SELECT calling_station, COUNT(*) as count
        FROM accounting_events
        GROUP BY calling_station
        ORDER BY count DESC
        LIMIT 5
    """
    rows = run_query(query)
    if rows is None:
        rows = []
    logger.info(f"[DB POLL] /api/unique-calling returned {len(rows)} rows")
    return jsonify(rows)

@app.route('/')
def serve_dashboard():
    return send_from_directory('/app', 'dashboard.html')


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
    logger.info("🚀 Starting AAA Proxy Dashboard Server")
    logger.info(f"   Postgres DSN: {POSTGRES_DSN}")
    logger.info(f"   Listening on {host}:{port}")
    logger.info(f"   Debug mode: {'on' if debug else 'off'} (reloader: {'on' if use_reloader else 'off'})")
    app.run(host=host, port=port, debug=debug, use_reloader=use_reloader)