-- Postgres Data Warehouse schema for IoT AAA Proxy
-- Collects and stores subscriber accounting records from PGW.
-- Supports:
--   * Session-based accounting (Start / Interim-Update / Stop)
--   * Event-based accounting (volume, time, QoS changes delivered in Interim-Updates)
--   * Interim updates per operator-defined intervals (Acct-Interim-Interval)
--   * High TPS concurrent IoT sessions
--   * Multi-customer / per-APN forwarding + filtering (via queries or tags)
--
-- Central DW: all records land here (raw + correlated).
-- Per-customer filtering can be done at query time or by having the ingester apply enterprise filters (future).

-- Raw events table (append-only fact table). One row per Accounting-Request received via Kafka.
CREATE TABLE IF NOT EXISTS accounting_events (
    id                  BIGSERIAL PRIMARY KEY,
    received_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- Core identification (from PGW / 3GPP)
    apn                 TEXT NOT NULL,                  -- Called-Station-Id (primary routing key for customers)
    status              TEXT NOT NULL,                  -- start | interim | stop
    session_id          TEXT NOT NULL,
    charging_id         TEXT,
    acct_unique_session_id TEXT,

    -- Subscriber / network (may be masked at source)
    username            TEXT,
    calling_station     TEXT,
    nas_ip              TEXT,
    nas_ipv6            TEXT,
    framed_ip           TEXT,
    framed_ipv6_prefix  TEXT,
    rat_type            TEXT,
    sgsn_mcc_mnc        TEXT,
    
    -- Additional telecom dimensioning fields (Requirement 4.9.6)
    imsi                TEXT,
    msisdn              TEXT,
    imei                TEXT,
    cell_id             TEXT,
    plmn                TEXT,
    serving_gw          TEXT,
    device_make         TEXT,

    -- Usage counters (populated on Interim + Stop; 0/NULL on Start)
    session_time        BIGINT,                         -- seconds
    input_octets        BIGINT,
    output_octets       BIGINT,
    input_packets       BIGINT,
    output_packets      BIGINT,

    -- Operator interim configuration + event context
    interim_interval    INTEGER,                        -- Acct-Interim-Interval as requested by operator/PGW

    -- Event time for time-series / DW queries (populated from message when available)
    event_time          TIMESTAMPTZ,

    -- Full fidelity
    raw_json            JSONB NOT NULL,                 -- original Kafka message for re-processing / extensibility

    CONSTRAINT status_check CHECK (status IN ('start','interim','stop'))
);

-- Indexes for common DW queries and high-TPS ingestion patterns
CREATE INDEX IF NOT EXISTS idx_accounting_events_apn_time ON accounting_events (apn, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_accounting_events_session ON accounting_events (session_id, received_at);
CREATE INDEX IF NOT EXISTS idx_accounting_events_status ON accounting_events (status, received_at);
CREATE INDEX IF NOT EXISTS idx_accounting_events_event_time ON accounting_events (event_time);
CREATE INDEX IF NOT EXISTS idx_accounting_events_raw_gin ON accounting_events USING GIN (raw_json);

-- Correlated sessions table (updated in place by ingester loop).
-- This gives "complete CDR" like records directly in SQL (better than file-only).
-- On Start: insert skeleton.
-- On Interim: update counters + last seen.
-- On Stop: finalize duration, mark complete.
CREATE TABLE IF NOT EXISTS sessions (
    session_key         TEXT PRIMARY KEY,               -- session_id or session_id:charging_id
    apn                 TEXT NOT NULL,
    username            TEXT,
    calling_station     TEXT,
    charging_id         TEXT,
    rat_type            TEXT,
    nas_ip              TEXT,
    framed_ip           TEXT,
    
    imsi                TEXT,
    msisdn              TEXT,
    imei                TEXT,
    cell_id             TEXT,
    plmn                TEXT,
    serving_gw          TEXT,
    device_make         TEXT,

    start_ts            TIMESTAMPTZ,
    stop_ts             TIMESTAMPTZ,
    last_update_ts      TIMESTAMPTZ,

    duration_sec        BIGINT,
    input_octets        BIGINT DEFAULT 0,
    output_octets       BIGINT DEFAULT 0,
    input_packets       BIGINT DEFAULT 0,
    output_packets      BIGINT DEFAULT 0,

    interim_interval    INTEGER,
    record_count        INTEGER DEFAULT 0,              -- how many events contributed (start + interims + stop)

    status              TEXT DEFAULT 'active',          -- active | complete | incomplete
    raw_start_json      JSONB,
    raw_stop_json       JSONB
);

CREATE INDEX IF NOT EXISTS idx_sessions_apn ON sessions (apn);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions (status);
CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions (start_ts);

-- Optional lightweight aggregate table (can be populated by scheduled job or triggers later)
-- For now the ingester + queries on events/sessions is sufficient for DW use.

-- Helpful view for per-customer (example). Customers can query with their APN filter.
-- In practice, use RLS or separate read roles, or materialized filtered exports.
CREATE OR REPLACE VIEW v_customer_accounting AS
SELECT
    e.*,
    s.duration_sec AS session_duration_sec,
    s.status AS session_status
FROM accounting_events e
LEFT JOIN sessions s ON s.session_key = e.session_id OR s.session_key = e.session_id || ':' || COALESCE(e.charging_id, '');

COMMENT ON TABLE accounting_events IS 'Raw PGW RADIUS accounting records (session + event based). Source: Kafka radius-accounting-events.';
COMMENT ON TABLE sessions IS 'Correlated session state derived from Start/Interim/Stop sequence. Serves as in-DB CDR.';

-- For high volume: consider partitioning by received_at (monthly) in production.
-- Example (manual): CREATE TABLE accounting_events_2026_06 PARTITION OF ... ; etc.

-- Simple daily aggregate table (DW pattern for fast analytics / billing rollups).
-- Can be populated by the ingester on Stop or by a sidecar job.
CREATE TABLE IF NOT EXISTS accounting_daily (
    day                 DATE NOT NULL,
    apn                 TEXT NOT NULL,
    events              BIGINT DEFAULT 0,
    starts              BIGINT DEFAULT 0,
    stops               BIGINT DEFAULT 0,
    total_input_octets  BIGINT DEFAULT 0,
    total_output_octets BIGINT DEFAULT 0,
    total_duration_sec  BIGINT DEFAULT 0,
    PRIMARY KEY (day, apn)
);

CREATE INDEX IF NOT EXISTS idx_accounting_daily_apn ON accounting_daily (apn, day DESC);

CREATE INDEX IF NOT EXISTS idx_sessions_calling_station ON sessions (calling_station);
CREATE INDEX IF NOT EXISTS idx_sessions_username ON sessions (username);

COMMENT ON TABLE accounting_daily IS 'Daily rollups derived from accounting_events for high-speed DW queries and per-customer reporting.';