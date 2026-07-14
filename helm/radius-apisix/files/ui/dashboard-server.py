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
- /api/reports/subscribers
- /api/reports/subscribers/summary
- /api/reports/subscribers/<subscriber_id>
"""

import os
import logging
import csv
import io
import smtplib
import decimal
import json
from email.message import EmailMessage
from flask import Flask, jsonify, request, send_from_directory, Response
from datetime import datetime

try:
    import pandas as pd
except ImportError:
    pd = None

try:
    from apscheduler.schedulers.background import BackgroundScheduler
    scheduler = BackgroundScheduler()
    scheduler.start()
except ImportError:
    scheduler = None


# Enable logging for all requests (GET, etc.)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder='.')

# --- Fix: handle Decimal/datetime from psycopg2 for ALL Flask versions ---
def _safe_val(v):
    """Convert any psycopg2 non-JSON-native type to a JSON-safe Python type."""
    import datetime as _dt
    if v is None:
        return None
    if isinstance(v, decimal.Decimal):
        return int(v) if v % 1 == 0 else float(v)
    if isinstance(v, (bytes, bytearray)):
        return v.decode('utf-8', errors='replace')
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.isoformat()
    return v

def _safe_row(row):
    """Convert all values in a row dict to JSON-safe types."""
    return {k: _safe_val(v) for k, v in row.items()}

# Flask 2.2+ uses json_provider_class; older uses json_encoder. Support both.
try:
    from flask.json.provider import DefaultJSONProvider
    class _SafeProvider(DefaultJSONProvider):
        def default(self, obj):
            return _safe_val(obj) if not isinstance(obj, type(None)) else None
    app.json_provider_class = _SafeProvider
    app.json = _SafeProvider(app)
except ImportError:
    class _SafeEncoder(json.JSONEncoder):
        def default(self, obj):
            v = _safe_val(obj)
            if v is obj:  # unchanged — let parent raise
                return super().default(obj)
            return v
    app.json_encoder = _SafeEncoder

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
    logger.info(f"[DB POLL] Running query: {query[:120]}...")
    conn = get_db_connection()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute(query, params or ())
                rows = cur.fetchall()
            conn.close()
            logger.info(f"[DB POLL] Query returned {len(rows)} rows")
            # Convert every value to a JSON-safe Python native type
            return [_safe_row(dict(row)) for row in rows]
        except Exception as e:
            logger.error(f"[DB POLL] Query error: {e}")
            conn.close()
    return None


@app.route("/api/debug")
def get_debug():
    """Quick diagnostic endpoint: confirms DB connection, row counts, and column types."""
    result = {"db": "unreachable", "counts": {}, "sample_event": None, "sample_session": None}
    try:
        r = run_query("SELECT COUNT(*) AS cnt FROM accounting_events")
        result["counts"]["accounting_events"] = int(r[0]["cnt"]) if r else 0
        r = run_query("SELECT COUNT(*) AS cnt FROM sessions")
        result["counts"]["sessions"] = int(r[0]["cnt"]) if r else 0
        r = run_query("SELECT * FROM accounting_events ORDER BY received_at DESC LIMIT 1")
        result["sample_event"] = r[0] if r else None
        r = run_query("SELECT * FROM sessions ORDER BY last_update_ts DESC LIMIT 1")
        result["sample_session"] = r[0] if r else None
        result["db"] = "ok"
    except Exception as e:
        result["error"] = str(e)
    return jsonify(result)

@app.route("/api/stats")
def get_stats():
    logger.info("[DB POLL] /api/stats called - polling Postgres")
    rows = run_query("SELECT COUNT(*) as cnt FROM accounting_events")
    total_events = int(rows[0]['cnt']) if rows else 0

    rows = run_query("SELECT COUNT(*) as cnt FROM sessions WHERE status='complete'")
    total_cdrs = int(rows[0]['cnt']) if rows else 0

    rows = run_query("SELECT COUNT(*) as cnt FROM sessions WHERE status != 'complete'")
    active = int(rows[0]['cnt']) if rows else 0

    rows = run_query("SELECT COUNT(DISTINCT apn) as cnt FROM accounting_events")
    apns = int(rows[0]['cnt']) if rows else 0

    # Cast to BIGINT in SQL to avoid Decimal serialisation issues
    rows = run_query("""
        SELECT COALESCE(SUM(CAST(input_octets AS BIGINT) + CAST(output_octets AS BIGINT)), 0)::BIGINT AS vol
        FROM sessions
    """)
    vol_bytes = int(rows[0]['vol']) if rows else 0

    rows = run_query("SELECT COUNT(*) as cnt FROM accounting_events WHERE received_at >= CURRENT_DATE")
    today = int(rows[0]['cnt']) if rows else 0

    logger.info(f"[DB POLL] /api/stats results: events={total_events}, cdrs={total_cdrs}, active={active}, apns={apns}, volume_bytes={vol_bytes}, today={today}")

    return jsonify({
        "total_events": total_events,
        "total_cdrs": total_cdrs,
        "active_sessions": active,
        "unique_apns": apns,
        "total_volume_gb": round(vol_bytes / (1024*1024*1024), 3) if vol_bytes else 0,
        "total_volume_bytes": vol_bytes,
        "events_today": today
    })

@app.route("/api/events")
def get_events():
    logger.info("[DB POLL] /api/events called")
    apn = request.args.get("apn") or None
    status = request.args.get("status") or None
    from_date = request.args.get("from") or None
    to_date = request.args.get("to") or None
    min_volume = int(request.args.get("min_volume", 0) or 0) * 1024 * 1024  # MB to bytes
    # Hard cap at 500 newest rows — browser and pod memory (128Mi) cannot handle large JSON arrays.
    # Pagination on the UI side handles display. Use ?full=1 to bypass for exports.
    full = request.args.get("full", "0") == "1"
    row_limit = 999999 if full else 500

    query = """
        SELECT received_at, apn, status, session_id, charging_id,
               username, calling_station, nas_ip, nas_ipv6, framed_ip, framed_ipv6_prefix,
               rat_type, sgsn_mcc_mnc, session_time,
               CAST(input_octets  AS BIGINT) AS input_octets,
               CAST(output_octets AS BIGINT) AS output_octets,
               input_packets, output_packets, interim_interval, event_time, raw_json,
               imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM accounting_events
        WHERE 1=1
    """
    params = []
    
    if apn:
        query += " AND apn = %s"
        params.append(apn)
    if status:
        query += " AND status = %s"
        params.append(status)
    if from_date:
        query += " AND received_at::date >= %s"
        params.append(from_date)
    if to_date:
        query += " AND received_at::date <= %s"
        params.append(to_date)
    if min_volume > 0:
        query += " AND (COALESCE(input_octets,0) + COALESCE(output_octets,0)) >= %s"
        params.append(min_volume)

    query += " ORDER BY received_at DESC LIMIT %s"
    params.append(row_limit)

    rows = run_query(query, tuple(params))
    if rows is None:
        rows = []

    logger.info(f"[DB POLL] /api/events returned {len(rows)} rows (cap={row_limit})")
    return jsonify(rows)

@app.route("/api/sessions")
def get_sessions():
    logger.info("[DB POLL] /api/sessions called")
    status = request.args.get("status")
    full = request.args.get("full", "0") == "1"
    row_limit = 999999 if full else 2000

    query = """
        SELECT SPLIT_PART(session_key, ':', 1) AS session_key, apn, status, start_ts, stop_ts,
               duration_sec,
               CAST(input_octets  AS BIGINT) AS input_octets,
               CAST(output_octets AS BIGINT) AS output_octets,
               record_count,
               imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM sessions
        ORDER BY last_update_ts DESC
        LIMIT %s
    """
    rows = run_query(query, (row_limit,))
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

def _subscriber_id_expr():
    """Primary subscriber key: IMSI/device (calling_station), fallback to username."""
    return "COALESCE(NULLIF(TRIM(calling_station), ''), NULLIF(TRIM(username), ''), 'unknown')"


@app.route("/api/reports/subscribers/summary")
def get_subscriber_report_summary():
    logger.info("[DB POLL] /api/reports/subscribers/summary called")
    apn = request.args.get("apn")
    from_date = request.args.get("from")
    to_date = request.args.get("to")

    where = " WHERE 1=1"
    params = []
    if apn:
        where += " AND apn = %s"
        params.append(apn)
    if from_date:
        where += " AND start_ts::date >= %s"
        params.append(from_date)
    if to_date:
        where += " AND COALESCE(stop_ts, last_update_ts)::date <= %s"
        params.append(to_date)
    
    params = tuple(params)
    sub_id = _subscriber_id_expr()

    query = f"""
        SELECT
            COUNT(DISTINCT {sub_id}) AS unique_subscribers,
            COUNT(*) AS total_sessions,
            COALESCE(SUM(record_count), 0)::BIGINT AS total_access_events,
            COALESCE(SUM(CAST(input_octets  AS BIGINT) + CAST(output_octets AS BIGINT)), 0)::BIGINT AS total_volume_bytes,
            COALESCE(SUM(duration_sec), 0)::BIGINT AS total_session_time_sec,
            COUNT(DISTINCT apn) AS unique_apns
        FROM sessions
        {where}
    """
    rows = run_query(query, params)
    summary = dict(rows[0]) if rows else {}

    top_query = f"""
        SELECT
            {sub_id} AS subscriber_id,
            COALESCE(SUM(CAST(input_octets AS BIGINT) + CAST(output_octets AS BIGINT)), 0)::BIGINT AS total_volume_bytes
        FROM sessions
        {where}
        GROUP BY subscriber_id
        ORDER BY total_volume_bytes DESC
        LIMIT 1
    """
    top_rows = run_query(top_query, params)
    if top_rows:
        summary["top_subscriber_id"] = top_rows[0].get("subscriber_id")
        summary["top_subscriber_volume_bytes"] = int(top_rows[0].get("total_volume_bytes", 0))

    vol = summary.get("total_volume_bytes", 0) or 0
    summary["total_volume_bytes"] = int(vol)
    summary["total_volume_gb"] = round(int(vol) / (1024 ** 3), 3) if vol else 0

    logger.info(f"[DB POLL] /api/reports/subscribers/summary: {summary}")
    return jsonify(summary)


@app.route("/api/reports/subscribers")
def get_subscriber_reports():
    logger.info("[DB POLL] /api/reports/subscribers called")
    apn = request.args.get("apn")
    from_date = request.args.get("from")
    to_date = request.args.get("to")
    min_volume = int(request.args.get("min_volume", 0)) * 1024 * 1024
    search = request.args.get("search")

    sub_id = _subscriber_id_expr()
    query = f"""
        SELECT
            {sub_id} AS subscriber_id,
            MAX(username) AS username,
            MAX(calling_station) AS calling_station,
            COUNT(*) AS total_sessions,
            COALESCE(SUM(record_count), 0)::BIGINT AS access_count,
            COUNT(*) FILTER (WHERE status = 'complete') AS disconnect_count,
            (COALESCE(SUM(record_count), 0) - COUNT(*) FILTER (WHERE status = 'complete'))::BIGINT AS interim_count,
            COUNT(DISTINCT apn) AS unique_apns,
            STRING_AGG(DISTINCT apn, ', ' ORDER BY apn) AS apns_accessed,
            COALESCE(SUM(CAST(input_octets  AS BIGINT)), 0)::BIGINT AS total_input_octets,
            COALESCE(SUM(CAST(output_octets AS BIGINT)), 0)::BIGINT AS total_output_octets,
            COALESCE(SUM(CAST(input_octets  AS BIGINT) + CAST(output_octets AS BIGINT)), 0)::BIGINT AS total_volume_bytes,
            COALESCE(SUM(duration_sec), 0)::BIGINT AS total_session_time_sec,
            ROUND(
                COALESCE(SUM(duration_sec), 0)::numeric
                / NULLIF(COUNT(*), 0),
                1
            )::BIGINT AS avg_session_time_sec,
            MIN(start_ts) AS first_access,
            MAX(last_update_ts) AS last_access,
            STRING_AGG(DISTINCT rat_type, ', ' ORDER BY rat_type) FILTER (WHERE rat_type IS NOT NULL) AS rat_types,
            MAX(imsi) AS imsi, MAX(msisdn) AS msisdn, MAX(imei) AS imei, MAX(device_make) AS device_make
        FROM sessions
        WHERE 1=1
        {where_clause}
        GROUP BY subscriber_id
        HAVING COALESCE(SUM(CAST(input_octets AS BIGINT) + CAST(output_octets AS BIGINT)), 0) >= %s
        ORDER BY total_volume_bytes DESC, access_count DESC
    """
    
    where_clause = ""
    params = []
    if apn:
        where_clause += " AND apn = %s"
        params.append(apn)
    if from_date:
        where_clause += " AND start_ts::date >= %s"
        params.append(from_date)
    if to_date:
        where_clause += " AND COALESCE(stop_ts, last_update_ts)::date <= %s"
        params.append(to_date)
    if search:
        where_clause += f" AND {sub_id} ILIKE %s"
        params.append(f"%{search}%")
        
    query = query.format(sub_id=sub_id, where_clause=where_clause)
    params.append(min_volume)
    params = tuple(params)

    rows = run_query(query, params)
    if rows is None:
        rows = []

    logger.info(f"[DB POLL] /api/reports/subscribers returned {len(rows)} rows")
    return jsonify(rows)


@app.route("/api/reports/subscribers/<subscriber_id>")
def get_subscriber_report_detail(subscriber_id):
    logger.info(f"[DB POLL] /api/reports/subscribers/{subscriber_id} called")
    apn = request.args.get("apn")
    from_date = request.args.get("from")
    to_date = request.args.get("to")
    sub_id = _subscriber_id_expr()

    summary_query = f"""
        SELECT
            {sub_id} AS subscriber_id,
            MAX(username) AS username,
            MAX(calling_station) AS calling_station,
            COUNT(*) AS total_sessions,
            SUM(record_count) AS access_count,
            COALESCE(SUM(input_octets + output_octets), 0) AS total_volume_bytes,
            COALESCE(SUM(duration_sec), 0) AS total_session_time_sec,
            MIN(start_ts) AS first_access,
            MAX(last_update_ts) AS last_access
        FROM sessions
        WHERE {sub_id} = %s
          {where_clause}
        GROUP BY subscriber_id
    """

    where_clause = ""
    where_clause_access = ""
    params = [subscriber_id]
    if apn:
        where_clause += " AND apn = %s"
        where_clause_access += " AND apn = %s"
        params.append(apn)
    if from_date:
        where_clause += " AND start_ts::date >= %s"
        where_clause_access += " AND received_at::date >= %s"
        params.append(from_date)
    if to_date:
        where_clause += " AND COALESCE(stop_ts, last_update_ts)::date <= %s"
        where_clause_access += " AND received_at::date <= %s"
        params.append(to_date)

    summary_query = summary_query.format(sub_id=sub_id, where_clause=where_clause)
    summary_rows = run_query(summary_query, tuple(params))

    sessions_query = """
        SELECT
            SPLIT_PART(session_key, ':', 1) AS session_key, apn, status, start_ts, stop_ts,
            duration_sec, input_octets, output_octets, record_count,
            username, calling_station, rat_type, framed_ip,
            imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM sessions
        WHERE (calling_station = %s OR username = %s)
          AND ( %s::text IS NULL OR apn = %s )
          AND ( %s::text IS NULL OR start_ts::date >= %s )
          AND ( %s::text IS NULL OR COALESCE(stop_ts, last_update_ts)::date <= %s )
        ORDER BY last_update_ts DESC
        LIMIT 50
    """
    sessions_query = sessions_query.format(where_clause=where_clause)
    session_rows = run_query(sessions_query, tuple([subscriber_id, subscriber_id] + params[1:]))

    access_query = f"""
        SELECT
            received_at, apn, status, session_id, charging_id,
            session_time, input_octets, output_octets, rat_type, framed_ip,
            imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM accounting_events
        WHERE {sub_id} = %s
          {where_clause_access}
        ORDER BY received_at DESC
        LIMIT 100
    """
    access_query = access_query.format(sub_id=sub_id, where_clause_access=where_clause_access)
    access_rows = run_query(access_query, tuple(params))

    return jsonify({
        "summary": summary_rows[0] if summary_rows else None,
        "sessions": session_rows or [],
        "access_events": access_rows or [],
    })


@app.route("/api/unique-calling")
def get_unique_calling():
    logger.info("[DB POLL] /api/unique-calling called")
    query = """
        SELECT calling_station, COUNT(*) as events
        FROM accounting_events
        GROUP BY calling_station
        ORDER BY events DESC
        LIMIT 1000
    """
    rows = run_query(query)
    if rows is None:
        rows = []
    logger.info(f"[DB POLL] /api/unique-calling returned {len(rows)} rows")
    return jsonify(rows)

@app.route('/')
def serve_dashboard():
    return send_from_directory('/app', 'dashboard.html')

@app.route('/api-docs')
def serve_swagger_ui():
    return send_from_directory('/app', 'swagger.html')

@app.route('/swagger.yaml')
def serve_swagger_yaml():
    return send_from_directory('/app', 'swagger.yaml')


@app.route("/api/reports/export")
def export_reports():
    logger.info("[EXPORT] /api/reports/export called")
    fmt = request.args.get("format", "csv")
    report_type = request.args.get("report", "events")
    apn = request.args.get("apn") or None
    status = request.args.get("status") or None
    from_date = request.args.get("from") or None
    to_date = request.args.get("to") or None
    min_volume = int(request.args.get("min_volume", 0) or 0) * 1024 * 1024
    
    # Quick DB query for export
    if report_type == "subscribers":
        sub_id = _subscriber_id_expr()
        
        where_clause = ""
        params = []
        if apn:
            where_clause += " AND apn = %s"
            params.append(apn)
        if from_date:
            where_clause += " AND received_at::date >= %s"
            params.append(from_date)
        if to_date:
            where_clause += " AND received_at::date <= %s"
            params.append(to_date)
        query = f"SELECT {sub_id} AS subscriber_id, MAX(username) AS username, MAX(calling_station) AS calling_station, MAX(imsi) as imsi, MAX(imei) as imei, COUNT(*) AS access_count, SUM(input_octets + output_octets) AS total_volume_bytes FROM accounting_events WHERE 1=1 {where_clause} GROUP BY subscriber_id HAVING SUM(input_octets + output_octets) >= %s ORDER BY total_volume_bytes DESC LIMIT 10000"
        params.append(min_volume)
        rows = run_query(query, tuple(params)) or []
    if request.args.get("type") == "events":
        where_clause = ""
        params = []
        if apn:
            where_clause += " AND apn = %s"
            params.append(apn)
        if status:
            where_clause += " AND status = %s"
            params.append(status)
        if from_date:
            where_clause += " AND received_at::date >= %s"
            params.append(from_date)
        if to_date:
            where_clause += " AND received_at::date <= %s"
            params.append(to_date)
        if min_volume > 0:
            where_clause += " AND ((input_octets + output_octets) >= %s)"
            params.append(min_volume)
            
        query = f"SELECT received_at, apn, status, session_id, imsi, imei, msisdn, cell_id, plmn, serving_gw, device_make, input_octets, output_octets FROM accounting_events WHERE 1=1 {where_clause} ORDER BY received_at DESC LIMIT 10000"
        rows = run_query(query, tuple(params)) or []

    if fmt == "csv":
        si = io.StringIO()
        if rows:
            cw = csv.DictWriter(si, fieldnames=rows[0].keys())
            cw.writeheader()
            cw.writerows(rows)
        output = si.getvalue()
        return Response(output, mimetype="text/csv", headers={"Content-Disposition": f"attachment;filename=export_{report_type}.csv"})
    elif fmt == "xls" and pd is not None:
        df = pd.DataFrame(rows)
        output = io.BytesIO()
        df.to_excel(output, index=False, engine='openpyxl')
        output.seek(0)
        return Response(output, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment;filename=export_{report_type}.xlsx"})
    elif fmt == "pdf":
        try:
            from reportlab.pdfgen import canvas
            output = io.BytesIO()
            p = canvas.Canvas(output)
            p.drawString(100, 800, f"AAA Proxy Report: {report_type.upper()}")
            y = 770
            for r in rows[:40]: # Preview for PDF
                p.drawString(50, y, str(r)[:100])
                y -= 15
            p.showPage()
            p.save()
            output.seek(0)
            return Response(output, mimetype="application/pdf", headers={"Content-Disposition": f"attachment;filename=export_{report_type}.pdf"})
        except Exception as e:
            return str(e), 500
    
    return "Format not supported or missing library", 400

@app.route("/api/reports/schedule", methods=["POST"])
def schedule_report():
    data = request.json
    email = data.get("email")
    freq = data.get("frequency", "daily")
    report = data.get("report", "subscribers")
    
    if not scheduler:
        return jsonify({"error": "Scheduler not running"}), 500
        
    def send_email_job():
        logger.info(f"[EMAIL] Sending {report} report to {email}")
        pass
        
    if freq == "hourly":
        scheduler.add_job(send_email_job, 'interval', hours=1)
    elif freq == "daily":
        scheduler.add_job(send_email_job, 'interval', days=1)
    elif freq == "weekly":
        scheduler.add_job(send_email_job, 'interval', weeks=1)
        
    return jsonify({"status": "scheduled", "email": email, "frequency": freq, "report": report})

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