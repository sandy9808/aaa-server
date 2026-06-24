# Postgres Data Warehouse for AAA Accounting

This provides a production-capable data warehouse on top of the Kafka accounting stream.

## What it stores
- `accounting_events`: every record (Start, Interim-Update, Stop) from PGW.  
  Includes volume (octets + packets), time, `interim_interval` (operator defined), 3GPP fields, full `raw_json`.
- `sessions`: correlated sessions (updated live in the ingester loop).  
  Use this for CDR-style queries instead of (or in addition to) file CDRs.

Supports all requirements:
- Session-based + Event-based accounting
- Interim updates at operator intervals
- High TPS (COPY + batching in continuous `while` processing loop)
- Configurable selection (allowedApns) + per-customer filtering (SQL on apn + fields)
- Multiple destinations (Kafka real-time sinks + this DW for analytics)

## Enable
```yaml
postgres:
  enabled: true
  warehouse:
    enabled: true
    batchSize: 200
    allowedApns: ""   # or "APN1,APN2" for subset
```

## The loop
See `ingest_to_postgres.py` — standard KafkaConsumer poll → parse → accumulate → COPY/insert on batch or timer. Runs forever in the `warehouse-writer` pod.

## Query examples
See `sample_queries.sql`.

## Grafana
When both grafana + postgres enabled, a "Postgres-DW" datasource is auto-provisioned.

## High TPS tips
- Increase `batchSize` and replicas of writer (if using multiple partitions).
- Add monthly partitioning on `accounting_events.received_at` for very large scale.
- Monitor insert rate from the pod logs.

This complements (does not replace) the per-enterprise real-time sinks.