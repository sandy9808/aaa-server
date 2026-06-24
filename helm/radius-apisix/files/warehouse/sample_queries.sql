-- Sample queries for the Postgres Data Warehouse
-- Use after enabling postgres + warehouse-writer and sending accounting traffic.

-- 1. Recent events for a specific IoT customer / APN (per-customer filtering)
SELECT received_at, status, session_id, input_octets, output_octets, session_time, interim_interval
FROM accounting_events
WHERE apn = 'OLA.Electric'
ORDER BY received_at DESC
LIMIT 50;

-- 2. All Stop records (billing relevant) with usage > threshold for a customer
SELECT apn, session_id, charging_id, username, calling_station,
       input_octets + output_octets AS total_bytes,
       session_time,
       received_at
FROM accounting_events
WHERE status = 'stop'
  AND apn = 'Ather.Motors'
  AND (input_octets + output_octets) > 1000000
ORDER BY received_at DESC;

-- 3. Active / incomplete sessions (event-based or long running)
SELECT apn, session_key, start_ts, last_update_ts, record_count,
       input_octets, output_octets,
       status
FROM sessions
WHERE status = 'active'
ORDER BY last_update_ts DESC;

-- 4. Completed CDRs (correlated in DB - great replacement/enhancement for file CDRs)
SELECT apn, session_key, start_ts, stop_ts, duration_sec,
       input_octets, output_octets, input_packets, output_packets,
       record_count
FROM sessions
WHERE status = 'complete'
  AND apn = 'JIOCIOT2'
ORDER BY stop_ts DESC
LIMIT 20;

-- 5. Event-based accounting detection: interims with usage deltas (QoS/volume/time changes)
SELECT apn, session_id, status, received_at,
       input_octets, output_octets,
       interim_interval,
       raw_json->>'rat_type' as rat
FROM accounting_events
WHERE status = 'interim'
  AND (input_octets > 0 OR output_octets > 0)
  AND interim_interval > 0
ORDER BY received_at DESC
LIMIT 30;

-- 6. Per-customer volume summary (last 24h)
SELECT apn,
       COUNT(*) FILTER (WHERE status='start') as starts,
       COUNT(*) FILTER (WHERE status='stop') as stops,
       SUM(input_octets) as total_in,
       SUM(output_octets) as total_out,
       AVG(session_time) FILTER (WHERE status='stop') as avg_session_sec
FROM accounting_events
WHERE received_at > now() - interval '24 hours'
GROUP BY apn
ORDER BY total_out DESC;

-- 7. Find sessions with QoS / interim interval changes (operator defined)
SELECT DISTINCT session_id, apn, interim_interval
FROM accounting_events
WHERE interim_interval > 60
ORDER BY apn;

-- 8. Raw fidelity lookup (for debugging a specific session)
SELECT raw_json
FROM accounting_events
WHERE session_id = 'YOUR-SESSION-ID-HERE'
ORDER BY received_at;

-- Tip: Create per-customer materialized views or use RLS for isolation in production.
-- For very high TPS, partition accounting_events by month on received_at.