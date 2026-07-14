with open("helm/radius-apisix/files/ui/dashboard-server.py", "r") as f:
    content = f.read()

# Fix /api/reports/subscribers
sub_orig = """    sub_id = _subscriber_id_expr()
    query = f\"\"\"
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
    \"\"\""""
sub_new = sub_orig.replace('query = f"""', 'query = """')
content = content.replace(sub_orig, sub_new)

# Fix summary_query in detail endpoint
sum_orig = """    summary_query = f\"\"\"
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
    \"\"\""""
sum_new = sum_orig.replace('summary_query = f"""', 'summary_query = """')
content = content.replace(sum_orig, sum_new)

# Fix access_query in detail endpoint
acc_orig = """    access_query = f\"\"\"
        SELECT
            received_at, apn, status, session_id, charging_id,
            session_time, input_octets, output_octets, rat_type, framed_ip,
            imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM accounting_events
        WHERE {sub_id} = %s
          {where_clause_access}
        ORDER BY received_at DESC
        LIMIT 100
    \"\"\""""
acc_new = acc_orig.replace('access_query = f"""', 'access_query = """')
content = content.replace(acc_orig, acc_new)

# Fix sessions_query
sess_orig = """    sessions_query = \"\"\"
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
    \"\"\"
    sessions_query = sessions_query.format(where_clause=where_clause)
    session_rows = run_query(sessions_query, tuple([subscriber_id, subscriber_id] + params[1:]))"""

sess_new = """    sessions_query = \"\"\"
        SELECT
            SPLIT_PART(session_key, ':', 1) AS session_key, apn, status, start_ts, stop_ts,
            duration_sec, input_octets, output_octets, record_count,
            username, calling_station, rat_type, framed_ip,
            imsi, msisdn, imei, cell_id, plmn, serving_gw, device_make
        FROM sessions
        WHERE (calling_station = %s OR username = %s)
          {where_clause}
        ORDER BY last_update_ts DESC
        LIMIT 50
    \"\"\"
    sessions_query = sessions_query.format(where_clause=where_clause)
    session_rows = run_query(sessions_query, tuple([subscriber_id, subscriber_id] + params[1:]))"""
content = content.replace(sess_orig, sess_new)

with open("helm/radius-apisix/files/ui/dashboard-server.py", "w") as f:
    f.write(content)
