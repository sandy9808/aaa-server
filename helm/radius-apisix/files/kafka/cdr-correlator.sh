#!/bin/sh
# 2.7 CDR generation (Phase 2: local storage + sFTP push)
# Consumes radius-accounting-events, correlates per (session_id + charging_id)
# On Stop (or large time/volume delta) emits a single CDR record.
set -eu

BROKER="${BROKER:-kafka-broker:9092}"
TOPIC="${TOPIC:-radius-accounting-events}"
GROUP="${GROUP:-cdr-correlator}"
CDR_DIR="${CDR_DIR:-/cdrs}"
mkdir -p "${CDR_DIR}" /tmp/cdr-sessions

echo "[*] CDR correlator starting. Broker=${BROKER} topic=${TOPIC} dir=${CDR_DIR}"

state_file() {
    sid="$1"
    echo "/tmp/cdr-sessions/${sid}.state"
}

emit_cdr() {
    sid="$1"
    sf=$(state_file "$sid")
    [ -f "$sf" ] || return 0

    . "$sf" 2>/dev/null || true

    now=$(date +%s)
    start_ts=${start_ts:-$now}
    stop_ts=${stop_ts:-$now}
    dur=$(( stop_ts - start_ts ))
    [ $dur -lt 0 ] && dur=0

    in=${in_octets:-0}
    out=${out_octets:-0}
    in_pkts=${in_pkts:-0}
    out_pkts=${out_pkts:-0}
    ii_val=${interim_interval:-0}

    cdr_json="{\"cdr_id\":\"${sid}\",\"apn\":\"${apn:-}\",\"username\":\"${username:-}\",\"calling_station\":\"${calling_station:-}\",\"session_id\":\"${sid}\",\"charging_id\":\"${charging_id:-}\",\"rat_type\":\"${rat_type:-}\",\"start_ts\":${start_ts},\"stop_ts\":${stop_ts},\"duration_sec\":${dur},\"input_octets\":${in},\"output_octets\":${out},\"input_packets\":${in_pkts},\"output_packets\":${out_pkts},\"nas_ip\":\"${nas_ip:-}\",\"framed_ip\":\"${framed_ip:-}\",\"interim_interval\":${ii_val},\"status\":\"complete\",\"generated_at\":\"$(date -Iseconds)\"}"

    fname="${CDR_DIR}/cdr-${sid}-$(date +%s).json"
    echo "$cdr_json" > "$fname"
    echo "[CDR] $cdr_json"

    if [ "${SFTP_ENABLED:-false}" = "true" ] && [ -n "${SFTP_HOST:-}" ]; then
        fname_base=$(basename "$fname")
        sftp_url="sftp://${SFTP_HOST}:${SFTP_PORT:-22}${SFTP_REMOTE_DIR:-/upload/cdrs}/${fname_base}"
        if [ -f "${SFTP_KEY}" ] && [ -r "${SFTP_KEY}" ]; then
            # Phase 2: key-based auth
            curl -sS --key "${SFTP_KEY}" -T "$fname" \
              -u "${SFTP_USER}:" \
              "$sftp_url" \
              || echo "[CDR-sftp] key push failed for $fname" >&2
        else
            # password auth (less secure, for demo)
            curl -sS -T "$fname" \
              -u "${SFTP_USER}:${SFTP_PASS}" \
              "$sftp_url" \
              || echo "[CDR-sftp] password push failed for $fname" >&2
        fi
    fi

    rm -f "$sf"
}

update_session() {
    line="$1"
    json=$(echo "$line" | sed 's/^CreateTime:[0-9]*[[:space:]]*//')

    get() { echo "$json" | sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p" | head -1; }
    getn() { echo "$json" | sed -n "s/.*\"$1\":\([0-9][0-9]*\).*/\1/p" | head -1; }

    sid=$(get session_id)
    chg=$(get charging_id)
    key="${sid}"
    [ -n "$chg" ] && key="${sid}:${chg}"

    [ -z "$sid" ] && return 0

    sf=$(state_file "$key")

    status=$(get status)
    apn=$(get apn)
    user=$(get username)
    csi=$(get calling_station)
    rt=$(get rat_type)
    nip=$(get nas_ip)
    fip=$(get framed_ip)
    t=$(getn session_time)
    i=$(getn input_octets)
    o=$(getn output_octets)
    ipkts=$(getn input_packets)
    opkts=$(getn output_packets)
    ii=$(getn interim_interval)

    ts=$(date +%s)

    if [ ! -f "$sf" ]; then
        {
            echo "sid='$sid'"
            echo "charging_id='$chg'"
            echo "apn='$apn'"
            echo "username='$user'"
            echo "calling_station='$csi'"
            echo "rat_type='$rt'"
            echo "nas_ip='$nip'"
            echo "framed_ip='$fip'"
            echo "start_ts=$ts"
            echo "in_octets=${i:-0}"
            echo "out_octets=${o:-0}"
            echo "in_pkts=${ipkts:-0}"
            echo "out_pkts=${opkts:-0}"
            echo "interim_interval=${ii:-0}"
        } > "$sf"
    else
        . "$sf" 2>/dev/null || true
        new_in=${i:-0}
        new_out=${o:-0}
        new_ipk=${ipkts:-0}
        new_opk=${opkts:-0}
        [ "${new_in}" -gt "${in_octets:-0}" ] 2>/dev/null && in_octets=$new_in || in_octets=${in_octets:-0}
        [ "${new_out}" -gt "${out_octets:-0}" ] 2>/dev/null && out_octets=$new_out || out_octets=${out_octets:-0}
        [ "${new_ipk}" -gt "${in_pkts:-0}" ] 2>/dev/null && in_pkts=$new_ipk || in_pkts=${in_pkts:-0}
        [ "${new_opk}" -gt "${out_pkts:-0}" ] 2>/dev/null && out_pkts=$new_opk || out_pkts=${out_pkts:-0}
        [ "${ii:-0}" -gt "${interim_interval:-0}" ] 2>/dev/null && interim_interval=$ii || interim_interval=${interim_interval:-0}
        {
            echo "sid='$sid'"
            echo "charging_id='$chg'"
            echo "apn='$apn'"
            echo "username='$user'"
            echo "calling_station='$csi'"
            echo "rat_type='$rt'"
            echo "nas_ip='$nip'"
            echo "framed_ip='$fip'"
            echo "start_ts=${start_ts:-$ts}"
            echo "in_octets=${in_octets}"
            echo "out_octets=${out_octets}"
            echo "in_pkts=${in_pkts}"
            echo "out_pkts=${out_pkts}"
            echo "interim_interval=${interim_interval}"
            echo "last_update=$ts"
        } > "$sf"
    fi

    if [ "$status" = "stop" ]; then
        . "$sf" 2>/dev/null || true
        stop_ts=$ts
        echo "stop_ts=$stop_ts" >> "$sf"
        emit_cdr "$key"
    fi
}

# Consume and process
/opt/bitnami/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server "${BROKER}" \
  --topic "${TOPIC}" \
  --group "${GROUP}" \
  --property print.timestamp=true \
| while IFS= read -r line; do
    update_session "$line"
  done