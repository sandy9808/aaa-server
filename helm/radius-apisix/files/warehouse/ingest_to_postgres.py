#!/usr/bin/env python3
"""
Postgres Data Warehouse Ingester for IoT AAA Proxy.
Continuous processing loop.

- Consumes from Kafka topic (radius-accounting-events)
- Writes every Accounting record (Start / Interim / Stop) to accounting_events (raw + typed columns)
- Maintains correlated sessions table (insert on start, update counters on interim, finalize on stop)
- Supports session-based + event-based accounting (interims carry volume/time/QoS deltas)
- Operator interim intervals are captured
- High TPS: batched inserts (executemany or COPY), flush on size or timer
- Multi-customer friendly: all records stored centrally with APN. Per-customer filters applied at query time
  or by configuring separate filtered writers in future.

Designed to run forever (while True loop).

Env vars (injected by Helm):
  BROKER, TOPIC, GROUP, POSTGRES_DSN, BATCH_SIZE, FLUSH_SECS, CORRELATE_SESSIONS
"""

import os
import sys
import json
import time
import signal
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

try:
    from kafka import KafkaConsumer
except ImportError:
    print("[*] Installing kafka-python ...", flush=True)
    os.system("pip install kafka-python --quiet")
    from kafka import KafkaConsumer

try:
    import psycopg2
    from psycopg2.extras import execute_values, RealDictCursor
except ImportError:
    print("[*] Installing psycopg2-binary ...", flush=True)
    os.system("pip install psycopg2-binary --quiet")
    import psycopg2
    from psycopg2.extras import execute_values, RealDictCursor

# Config from environment (Helm values)
BROKER = os.environ.get("BROKER", "kafka-broker:9092")
TOPIC = os.environ.get("TOPIC", "radius-accounting-events")
GROUP = os.environ.get("GROUP", "postgres-warehouse-writer")
POSTGRES_DSN = os.environ.get("POSTGRES_DSN", "host=postgres port=5432 user=radiusdw password=radiusdw-secret-change-me dbname=radius_accounting sslmode=disable")

BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "200"))
FLUSH_INTERVAL = int(os.environ.get("FLUSH_SECS", "5"))
CORRELATE = os.environ.get("CORRELATE_SESSIONS", "true").lower() == "true"

# Optional per-customer / selection filtering for the DW writer (comma separated APNs)
# This allows the central DW to only persist records for selected customers if desired.
ALLOWED_APNS = set(x.strip() for x in os.environ.get("ALLOWED_APNS", "").split(",") if x.strip())

RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "0"))

def prune_old_events(cur, days: int):
    """Retention for DW: prune old accounting events and completed sessions.
    Helps keep high-TPS IoT volume manageable."""
    if days <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - __import__("datetime").timedelta(days=days)).isoformat()
    cur.execute("DELETE FROM accounting_events WHERE received_at < %s", (cutoff,))
    ev = cur.rowcount or 0
    cur.execute("DELETE FROM sessions WHERE start_ts < %s AND status = 'complete'", (cutoff,))
    sess = cur.rowcount or 0
    if ev or sess:
        print(f"[DW] Retention prune: removed {ev} events, {sess} sessions (>{days}d)", flush=True)
    return ev + sess

# Stats for the loop
TOTAL_PROCESSED = 0
CYCLE_START = time.time()

print(f"[*] Postgres DW Ingester starting")
print(f"[*] Broker={BROKER} Topic={TOPIC} Group={GROUP}")
print(f"[*] PG DSN (sanitized) host={BROKER.split(':')[0] if ':' in BROKER else 'postgres'} db={POSTGRES_DSN.split('dbname=')[-1].split()[0] if 'dbname=' in POSTGRES_DSN else 'radius_accounting'}")
print(f"[*] Batch={BATCH_SIZE} Flush={FLUSH_INTERVAL}s CorrelateSessions={CORRELATE} AllowedApns={ALLOWED_APNS or 'ALL'} RetentionDays={RETENTION_DAYS}")

# Global state
running = True
batch: List[Dict[str, Any]] = []
last_flush = time.time()
conn: Optional[psycopg2.extensions.connection] = None
cursor = None

def handle_sigterm(signum, frame):
    global running
    print("[*] SIGTERM received, flushing and shutting down...", flush=True)
    running = False
    flush_batch(force=True)
    if conn:
        conn.commit()
        conn.close()
    sys.exit(0)

signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

def get_pg_connection():
    global conn, cursor
    if conn is None or conn.closed:
        print("[*] Connecting to Postgres...", flush=True)
        conn = psycopg2.connect(POSTGRES_DSN)
        conn.autocommit = False
        cursor = conn.cursor()
        # Ensure schema exists (idempotent)
        try:
            with open("/scripts/schema.sql") as f:
                cursor.execute(f.read())
            conn.commit()
            print("[*] Schema ensured", flush=True)
        except Exception as e:
            print(f"[warn] Schema init issue (may be already applied): {e}", flush=True)
            conn.rollback()
    return conn, cursor

def parse_message(line: str) -> Optional[Dict[str, Any]]:
    """Parse a line from kafka-console-consumer or direct JSON."""
    if not line or not line.strip():
        return None
    line = line.strip()
    # Handle kafka-console-consumer --property print.timestamp=true format
    if line.startswith("CreateTime:") or "\t" in line[:30]:
        # strip prefix
        parts = line.split(" ", 1)
        if len(parts) > 1:
            line = parts[1]
    try:
        return json.loads(line)
    except Exception:
        # Some messages may have CreateTime prefix
        if "{" in line:
            try:
                return json.loads(line[line.find("{"):])
            except:
                pass
        return None

def extract_field(msg: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if k in msg and msg[k] not in (None, "", "null"):
            return msg[k]
    return default

def to_int(val: Any, default: int = 0) -> int:
    try:
        return int(val) if val is not None else default
    except (ValueError, TypeError):
        return default

def make_session_key(msg: Dict[str, Any]) -> str:
    sid = extract_field(msg, "session_id", "Acct-Session-Id", default="")
    chg = extract_field(msg, "charging_id", "3GPP-Charging-Id", default="")
    return f"{sid}:{chg}" if chg else sid

def get_event_time(msg: Dict[str, Any]) -> Optional[str]:
    """Try to extract a good event timestamp from the record for DW time-based queries."""
    ts = extract_field(msg, "event_timestamp", "Event-Timestamp", "event_ts")
    if ts:
        try:
            # Accept epoch seconds or ISO
            if str(ts).isdigit():
                return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
            return ts
        except Exception:
            pass
    return None

def flush_batch(force: bool = False):
    global batch, last_flush, TOTAL_PROCESSED
    if not batch:
        return
    now = time.time()
    if not force and len(batch) < BATCH_SIZE and (now - last_flush) < FLUSH_INTERVAL:
        return

    conn, cur = get_pg_connection()
    try:
        # High TPS COPY path (append-only DW table). Excellent for IoT volume.
        # Formatted in tab-separated values using backslash escaping for Postgres COPY TEXT mode.
        from io import StringIO
        
        def pg_escape(val):
            if val is None:
                return "\\N"
            val_str = str(val)
            return val_str.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")

        lines = []
        for m in batch:
            apn = extract_field(m, "apn", "called_station", default="unknown")
            status = extract_field(m, "status", default="interim")
            et = get_event_time(m)
            
            row = [
                pg_escape(apn),
                pg_escape(status),
                pg_escape(extract_field(m, "session_id")),
                pg_escape(extract_field(m, "charging_id")),
                pg_escape(extract_field(m, "acct_unique_session_id")),
                pg_escape(extract_field(m, "username")),
                pg_escape(extract_field(m, "calling_station")),
                pg_escape(extract_field(m, "nas_ip")),
                pg_escape(extract_field(m, "nas_ipv6")),
                pg_escape(extract_field(m, "framed_ip")),
                pg_escape(extract_field(m, "framed_ipv6_prefix")),
                pg_escape(extract_field(m, "rat_type")),
                pg_escape(extract_field(m, "sgsn_mcc_mnc")),
                pg_escape(extract_field(m, "imsi", "3GPP-IMSI")),
                pg_escape(extract_field(m, "msisdn", "3GPP-MSISDN")),
                pg_escape(extract_field(m, "imei", "3GPP-IMEISV")),
                pg_escape(extract_field(m, "cell_id", "3GPP-User-Location-Info", "3GPP-CGSA")),
                pg_escape(extract_field(m, "plmn", "3GPP-SGSN-MCC-MNC")),
                pg_escape(extract_field(m, "serving_gw", "3GPP-SGSN-Address")),
                pg_escape(extract_field(m, "device_make", "Hardware-Type")),
                pg_escape(to_int(extract_field(m, "session_time"))),
                pg_escape(to_int(extract_field(m, "input_octets"))),
                pg_escape(to_int(extract_field(m, "output_octets"))),
                pg_escape(to_int(extract_field(m, "input_packets"))),
                pg_escape(to_int(extract_field(m, "output_packets"))),
                pg_escape(to_int(extract_field(m, "interim_interval"))),
                pg_escape(et),
                pg_escape(json.dumps(m, ensure_ascii=False))
            ]
            lines.append("\t".join(row) + "\n")
            
        buf = StringIO("".join(lines))
        # Note: schema has event_time column after the usage fields
        cols = ("apn", "status", "session_id", "charging_id", "acct_unique_session_id",
                "username", "calling_station", "nas_ip", "nas_ipv6", "framed_ip",
                "framed_ipv6_prefix", "rat_type", "sgsn_mcc_mnc",
                "imsi", "msisdn", "imei", "cell_id", "plmn", "serving_gw", "device_make",
                "session_time", "input_octets", "output_octets", "input_packets", "output_packets",
                "interim_interval", "event_time", "raw_json")
        cur.copy_from(buf, "accounting_events", columns=cols, sep='\t')

        TOTAL_PROCESSED += len(batch)

        # 2. Correlated sessions (loop-friendly updates)
        if CORRELATE:
            for m in batch:
                apn = extract_field(m, "apn", "called_station", default="unknown")
                status = extract_field(m, "status", default="interim")
                sid = extract_field(m, "session_id")
                chg = extract_field(m, "charging_id")
                skey = make_session_key(m)

                if not sid:
                    continue

                username = extract_field(m, "username")
                csi = extract_field(m, "calling_station")
                rt = extract_field(m, "rat_type")
                nip = extract_field(m, "nas_ip")
                fip = extract_field(m, "framed_ip")
                
                imsi = extract_field(m, "imsi", "3GPP-IMSI")
                msisdn = extract_field(m, "msisdn", "3GPP-MSISDN")
                imei = extract_field(m, "imei", "3GPP-IMEISV")
                cell_id = extract_field(m, "cell_id", "3GPP-User-Location-Info", "3GPP-CGSA")
                plmn = extract_field(m, "plmn", "3GPP-SGSN-MCC-MNC")
                serving_gw = extract_field(m, "serving_gw", "3GPP-SGSN-Address")
                device_make = extract_field(m, "device_make", "Hardware-Type")

                ino = to_int(extract_field(m, "input_octets"))
                outo = to_int(extract_field(m, "output_octets"))
                inp = to_int(extract_field(m, "input_packets"))
                outp = to_int(extract_field(m, "output_packets"))
                stime = to_int(extract_field(m, "session_time"))
                ii = to_int(extract_field(m, "interim_interval"))

                now_ts = datetime.now(timezone.utc)

                if status == "start":
                    cur.execute("""
                        INSERT INTO sessions (
                            session_key, apn, username, calling_station, charging_id, rat_type,
                            nas_ip, framed_ip, 
                            imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make,
                            start_ts, last_update_ts, record_count,
                            input_octets, output_octets, input_packets, output_packets,
                            interim_interval, status, raw_start_json
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s, %s,%s,1,%s,%s,%s,%s,%s,'active',%s)
                        ON CONFLICT (session_key) DO NOTHING
                    """, (skey, apn, username, csi, chg, rt, nip, fip, 
                          imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make,
                          now_ts, now_ts,
                          ino, outo, inp, outp, ii, json.dumps(m)))
                else:
                    # interim or stop: accumulate max counters (typical for accounting)
                    cur.execute("""
                        UPDATE sessions SET
                            last_update_ts = %s,
                            record_count = record_count + 1,
                            input_octets = GREATEST(input_octets, %s),
                            output_octets = GREATEST(output_octets, %s),
                            input_packets = GREATEST(input_packets, %s),
                            output_packets = GREATEST(output_packets, %s),
                            interim_interval = GREATEST(COALESCE(interim_interval,0), %s),
                            raw_stop_json = CASE WHEN %s = 'stop' THEN %s ELSE raw_stop_json END
                        WHERE session_key = %s
                    """, (now_ts, ino, outo, inp, outp, ii, status, json.dumps(m) if status == 'stop' else None, skey))

                    if status == "stop":
                        cur.execute("""
                            UPDATE sessions SET
                                stop_ts = %s,
                                duration_sec = EXTRACT(EPOCH FROM (COALESCE(stop_ts, %s) - start_ts)),
                                status = 'complete'
                            WHERE session_key = %s AND status != 'complete'
                        """, (now_ts, now_ts, skey))

        conn.commit()
        print(f"[DW] flushed {len(batch)} records (events+{ 'sessions' if CORRELATE else 'no-sessions' })", flush=True)
    except Exception as ex:
        print(f"[ERROR] flush failed: {ex}", flush=True)
        try:
            conn.rollback()
        except:
            pass
    finally:
        batch.clear()
        last_flush = time.time()

def main_loop():
    global batch, TOTAL_PROCESSED, CYCLE_START

    def make_consumer():
        return KafkaConsumer(
            TOPIC,
            bootstrap_servers=BROKER,
            group_id=GROUP,
            enable_auto_commit=True,
            auto_offset_reset="earliest",
            value_deserializer=lambda v: v.decode("utf-8", errors="ignore"),
            consumer_timeout_ms=1000,
            max_poll_records=500,
        )

    print("[*] Entering resilient main processing loop (reconnects on failure)...", flush=True)

    # Initial retention prune on startup (DW maintenance)
    try:
        c0, cur0 = get_pg_connection()
        prune_old_events(cur0, RETENTION_DAYS)
    except Exception as e:
        print(f"[warn] initial prune: {e}", flush=True)

    consumer = None
    last_rate_log = time.time()

    while running:
        try:
            if consumer is None:
                consumer = make_consumer()
                print("[*] Kafka consumer (re)connected.", flush=True)
                try:
                    c, cur = get_pg_connection()
                    prune_old_events(cur, RETENTION_DAYS)
                except Exception as e:
                    print(f"[warn] PG connect in loop: {e}", flush=True)

            msg_pack = consumer.poll(timeout_ms=800)
            for tp, messages in msg_pack.items():
                for msg in messages:
                    parsed = parse_message(msg.value)
                    if parsed:
                        apn = parsed.get("apn") or parsed.get("called_station")
                        if not ALLOWED_APNS or (apn and apn in ALLOWED_APNS):
                            batch.append(parsed)

            now = time.time()
            # periodic flush + rate log
            do_flush = bool(batch) and (len(batch) >= BATCH_SIZE or (now - last_flush) > FLUSH_INTERVAL)
            if do_flush:
                flush_batch()
                # rough rate
                elapsed = max(1, now - CYCLE_START)
                rate = TOTAL_PROCESSED / elapsed
                print(f"[DW] total={TOTAL_PROCESSED} rate~{rate:.1f}/s batch_pending={len(batch)}", flush=True)
                last_rate_log = now

            if batch and (now - last_flush) > FLUSH_INTERVAL:
                flush_batch()

        except Exception as e:
            print(f"[warn] loop error (will reconnect): {e}", flush=True)
            time.sleep(3)
            try:
                if consumer:
                    consumer.close()
            except:
                pass
            consumer = None
            try:
                get_pg_connection()
            except:
                pass

    # final shutdown
    flush_batch(force=True)
    if consumer:
        consumer.close()
    print(f"[*] Shutdown. Total processed this run: {TOTAL_PROCESSED}", flush=True)

if __name__ == "__main__":
    main_loop()