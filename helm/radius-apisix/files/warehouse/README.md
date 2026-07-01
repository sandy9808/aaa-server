# Postgres Data Warehouse for AAA Accounting

This provides a production-capable data warehouse on top of the Kafka accounting stream.

## What it stores
- `accounting_events`: every record (Start, Interim-Update, Stop) from PGW.  
  Supports:
  - Session-based accounting (Start, Interim, Stop)
  - Event-based accounting (volume, time, QoS changes delivered in Interim-Updates)
  - Operator-defined interim updates (captures `Acct-Interim-Interval`)
  Includes typed columns for usage (octets + packets), `interim_interval`, 3GPP fields, and full `raw_json` for fidelity.
- `sessions`: correlated sessions (updated live in the ingester loop).  
  Use this for CDR-style queries instead of (or in addition to) file CDRs. Tracks start/stop, duration, accumulated counters.
- `accounting_daily`: daily aggregates per APN (events, totals, duration) for fast analytics.

Supports all requirements:
- Session-based + Event-based accounting from PGW
- Interim updates at operator-defined intervals
- High TPS (COPY for appends + batching in continuous `while` processing loop)
- Configurable selection (allowedApns in values) + per-customer filtering (SQL on apn + status + counters)
- Multiple destinations (Kafka real-time sinks + this DW for analytics / long-term storage)

## Enable
```yaml
postgres:
  enabled: true
  warehouse:
    enabled: true
    batchSize: 200
    flushIntervalSeconds: 5
    correlateSessions: true
    allowedApns: ""           # comma list for per-customer selection (e.g. "OLA.Electric")
    retentionDays: 90         # auto-prunes old data in the ingester loop
```

Full configuration options are in `values.yaml` under `postgres:` (includes resources, storage, auth).

## The loop (continuous processing)
See `ingest_to_postgres.py`:
- Kafka consumer loop (poll → parse → batch)
- High-TPS: uses `COPY` for append-only events (very fast for IoT volume)
- Maintains `sessions` table for correlation (Start + Interims + Stop)
- Applies `allowedApns` filter (configurable selection parameter)
- Periodic retention pruning
- Runs forever in the `warehouse-writer` Deployment

The ingester integrates directly with the existing Kafka topic used by aaa-server for all accounting records.

## Query examples
See `sample_queries.sql` (includes per-customer filters, event detection via Interims, CDR-like queries from sessions, daily aggregates, etc.).

## Grafana
When both `grafana.enabled` and `postgres.enabled` are true, a "Postgres-DW" datasource is auto-provisioned.

Prometheus + APISIX latency metrics (for proxy overhead on accounting records) are independent of the DW. See top-level `docs/observability-prometheus-and-latency.md`.

## High TPS tips
- Tune `batchSize` (default 200) and writer replicas.
- Use multiple Kafka partitions for parallelism.
- Add time-based partitioning on `received_at` for very large scale.
- Monitor via pod logs (rate logging included).
- The main `aaa-server` also has tuned thread pool (64 start / 256 max) for high concurrent IoT sessions.

This complements (does not replace) the per-enterprise real-time sinks and optional direct RADIUS fanout.