import re

with open("helm/radius-apisix/files/ui/dashboard-server.py", "r") as f:
    content = f.read()

# Fix /api/reports/subscribers/summary
summary_orig = """    where = \"\"\"
        WHERE ( %s::text IS NULL OR apn = %s )
          AND ( %s::text IS NULL OR start_ts::date >= %s )
          AND ( %s::text IS NULL OR COALESCE(stop_ts, last_update_ts)::date <= %s )
    \"\"\"
    params = (apn, apn, from_date, from_date, to_date, to_date)
    sub_id = _subscriber_id_expr()"""

summary_new = """    where = " WHERE 1=1"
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
    sub_id = _subscriber_id_expr()"""
content = content.replace(summary_orig, summary_new)


# Fix /api/reports/subscribers
subs_orig = """        FROM sessions
        WHERE ( %s::text IS NULL OR apn = %s )
          AND ( %s::text IS NULL OR start_ts::date >= %s )
          AND ( %s::text IS NULL OR COALESCE(stop_ts, last_update_ts)::date <= %s )
          AND ( %s::text IS NULL OR {sub_id} ILIKE %s )
        GROUP BY subscriber_id
        HAVING COALESCE(SUM(CAST(input_octets AS BIGINT) + CAST(output_octets AS BIGINT)), 0) >= %s
        ORDER BY total_volume_bytes DESC, access_count DESC
    \"\"\"
    search_pattern = f"%{search}%" if search else None
    params = (
        apn, apn,
        from_date, from_date,
        to_date, to_date,
        search_pattern, search_pattern,
        min_volume,
    )"""

subs_new = """        FROM sessions
        WHERE 1=1
        {where_clause}
        GROUP BY subscriber_id
        HAVING COALESCE(SUM(CAST(input_octets AS BIGINT) + CAST(output_octets AS BIGINT)), 0) >= %s
        ORDER BY total_volume_bytes DESC, access_count DESC
    \"\"\"
    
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
    params = tuple(params)"""
content = content.replace(subs_orig, subs_new)

# Fix /api/reports/subscribers/<sub_id>
sub_detail_orig = """        WHERE {sub_id} = %s
          AND ( %s::text IS NULL OR apn = %s )
          AND ( %s::text IS NULL OR start_ts::date >= %s )
          AND ( %s::text IS NULL OR COALESCE(stop_ts, last_update_ts)::date <= %s )"""

sub_detail_new = """        WHERE {sub_id} = %s
          {where_clause}"""
content = content.replace(sub_detail_orig, sub_detail_new)

access_detail_orig = """        WHERE {sub_id} = %s
          AND ( %s::text IS NULL OR apn = %s )
          AND ( %s::text IS NULL OR received_at::date >= %s )
          AND ( %s::text IS NULL OR received_at::date <= %s )"""
access_detail_new = """        WHERE {sub_id} = %s
          {where_clause_access}"""
content = content.replace(access_detail_orig, access_detail_new)

sub_detail_call = """    summary_rows = run_query(
        summary_query,
        (subscriber_id, apn, apn, from_date, from_date, to_date, to_date),
    )"""
sub_detail_call_new = """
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
    summary_rows = run_query(summary_query, tuple(params))"""
content = content.replace(sub_detail_call, sub_detail_call_new)

sub_detail_call2 = """    session_rows = run_query(
        sessions_query,
        (subscriber_id, subscriber_id, apn, apn, from_date, from_date, to_date, to_date),
    )"""
sub_detail_call2_new = """    sessions_query = sessions_query.format(where_clause=where_clause)
    session_rows = run_query(sessions_query, tuple([subscriber_id, subscriber_id] + params[1:]))"""
content = content.replace(sub_detail_call2, sub_detail_call2_new)

sub_detail_call3 = """    access_rows = run_query(
        access_query,
        (subscriber_id, apn, apn, from_date, from_date, to_date, to_date),
    )"""
sub_detail_call3_new = """    access_query = access_query.format(sub_id=sub_id, where_clause_access=where_clause_access)
    access_rows = run_query(access_query, tuple(params))"""
content = content.replace(sub_detail_call3, sub_detail_call3_new)

# Fix /api/reports/export
export_sub_orig = """query = f"SELECT {sub_id} AS subscriber_id, MAX(username) AS username, MAX(calling_station) AS calling_station, MAX(imsi) as imsi, MAX(imei) as imei, COUNT(*) AS access_count, SUM(input_octets + output_octets) AS total_volume_bytes FROM accounting_events WHERE (%s::text IS NULL OR apn = %s) AND (%s::text IS NULL OR received_at::date >= %s) AND (%s::text IS NULL OR received_at::date <= %s) GROUP BY subscriber_id HAVING SUM(input_octets + output_octets) >= %s ORDER BY total_volume_bytes DESC LIMIT 10000"
        rows = run_query(query, (apn, apn, from_date, from_date, to_date, to_date, min_volume)) or []"""
export_sub_new = """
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
        rows = run_query(query, tuple(params)) or []"""
content = content.replace(export_sub_orig, export_sub_new)

export_evt_orig = """        query = "SELECT received_at, apn, status, session_id, imsi, imei, msisdn, cell_id, plmn, serving_gw, device_make, input_octets, output_octets FROM accounting_events WHERE (%s::text IS NULL OR apn = %s) AND (%s::text IS NULL OR status = %s) AND (%s::text IS NULL OR received_at::date >= %s) AND (%s::text IS NULL OR received_at::date <= %s) AND ((input_octets + output_octets) >= %s) ORDER BY received_at DESC LIMIT 10000"
        rows = run_query(query, (apn, apn, status, status, from_date, from_date, to_date, to_date, min_volume)) or []"""
export_evt_new = """        where_clause = ""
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
        query = f"SELECT received_at, apn, status, session_id, imsi, imei, msisdn, cell_id, plmn, serving_gw, device_make, input_octets, output_octets FROM accounting_events WHERE ((input_octets + output_octets) >= %s) {where_clause} ORDER BY received_at DESC LIMIT 10000"
        params.insert(0, min_volume)
        rows = run_query(query, tuple(params)) or []"""
content = content.replace(export_evt_orig, export_evt_new)

with open("helm/radius-apisix/files/ui/dashboard-server.py", "w") as f:
    f.write(content)
