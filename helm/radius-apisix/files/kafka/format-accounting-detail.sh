#!/bin/sh
# Render Kafka accounting JSON in FreeRADIUS detail(8) stdout format.
# PII masking is now applied at the aaa-server (in FreeRADIUS request attributes)
# so that Kafka events and logs are masked at source (not only in consumer stdout).

json_get_str() {
	field="$1"
	json="$2"
	echo "$json" | sed -n "s/.*\"${field}\":\"\([^\"]*\)\".*/\1/p" | head -1
}

json_get_num() {
	field="$1"
	json="$2"
	echo "$json" | sed -n "s/.*\"${field}\":\([0-9][0-9]*\).*/\1/p" | head -1
}

status_to_acct_type() {
	case "$1" in
	start) echo "Start" ;;
	stop) echo "Stop" ;;
	interim) echo "Interim-Update" ;;
	*) echo "$1" ;;
	esac
}

format_accounting_detail() {
	raw_line="$1"

	create_ms=$(echo "$raw_line" | sed -n 's/^CreateTime:\([0-9][0-9]*\).*/\1/p')
	json=$(echo "$raw_line" | sed 's/^CreateTime:[0-9]*[[:space:]]*//')

	if [ -z "$create_ms" ]; then
		create_ms=$(($(date +%s) * 1000))
	fi
	ts_sec=$((create_ms / 1000))

	header_date=$(date -u -d "@${ts_sec}" "+%a %b %d %H:%M:%S %Y" 2>/dev/null \
		|| date -u -r "${ts_sec}" "+%a %b %d %H:%M:%S %Y")
	event_ts=$(date -u -d "@${ts_sec}" "+%b %d %Y %H:%M:%S %Z" 2>/dev/null \
		|| date -u -r "${ts_sec}" "+%b %d %Y %H:%M:%S %Z")

	username=$(json_get_str username "$json")
	status=$(json_get_str status "$json")
	called_station=$(json_get_str called_station "$json")
	calling_station=$(json_get_str calling_station "$json")
	session_id=$(json_get_str session_id "$json")
	nas_ip=$(json_get_str nas_ip "$json")
	nas_ipv6=$(json_get_str nas_ipv6 "$json")
	framed_ip=$(json_get_str framed_ip "$json")
	acct_unique=$(json_get_str acct_unique_session_id "$json")
	session_time=$(json_get_num session_time "$json")
	input_octets=$(json_get_num input_octets "$json")
	output_octets=$(json_get_num output_octets "$json")
	input_packets=$(json_get_num input_packets "$json")
	output_packets=$(json_get_num output_packets "$json")
	interim_interval=$(json_get_num interim_interval "$json")
	charging_id=$(json_get_str charging_id "$json")
	rat_type=$(json_get_str rat_type "$json")

	acct_status=$(status_to_acct_type "$status")

	printf '%s\n' "$header_date"
	[ -n "$username" ] && printf 'User-Name = "%s"\n' "$username"
	[ -n "$acct_status" ] && printf 'Acct-Status-Type = %s\n' "$acct_status"
	[ -n "$called_station" ] && printf 'Called-Station-Id = "%s"\n' "$called_station"
	[ -n "$calling_station" ] && printf 'Calling-Station-Id = "%s"\n' "$calling_station"
	[ -n "$session_id" ] && printf 'Acct-Session-Id = "%s"\n' "$session_id"
	[ -n "$charging_id" ] && printf '3GPP-Charging-Id = "%s"\n' "$charging_id"
	[ -n "$nas_ip" ] && printf 'NAS-IP-Address = %s\n' "$nas_ip"
	[ -n "$nas_ipv6" ] && printf 'NAS-IPv6-Address = %s\n' "$nas_ipv6"
	[ -n "$framed_ip" ] && printf 'Framed-IP-Address = %s\n' "$framed_ip"
	[ -n "$session_time" ] && printf 'Acct-Session-Time = %s\n' "$session_time"
	[ -n "$input_octets" ] && printf 'Acct-Input-Octets = %s\n' "$input_octets"
	[ -n "$output_octets" ] && printf 'Acct-Output-Octets = %s\n' "$output_octets"
	[ -n "$input_packets" ] && printf 'Acct-Input-Packets = %s\n' "$input_packets"
	[ -n "$output_packets" ] && printf 'Acct-Output-Packets = %s\n' "$output_packets"
	[ -n "$interim_interval" ] && [ "$interim_interval" != "0" ] && printf 'Acct-Interim-Interval = %s\n' "$interim_interval"
	[ -n "$rat_type" ] && printf '3GPP-RAT-Type = %s\n' "$rat_type"
	printf 'Event-Timestamp = "%s"\n' "$event_ts"
	[ -n "$acct_unique" ] && printf 'Acct-Unique-Session-Id = "%s"\n' "$acct_unique"
	printf 'Timestamp = %s\n' "$ts_sec"
	printf '\n'
}