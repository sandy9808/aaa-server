-- HTTP plugin exposing /radius/metrics in Prometheus format for Grafana.
-- Reads metrics from /tmp/radius_metrics.json written by the stream plugin.
-- Uses access phase + core.response.exit() to respond directly without upstream.

local core = require("apisix.core")
local cjson = require("cjson.safe")

local plugin_name = "radius-metrics-endpoint"

local METRICS_FILE = "/tmp/radius_metrics.json"

local schema = {
    type = "object",
    properties = {},
}

local _M = {
    version  = 0.3,
    priority = 15,
    name     = plugin_name,
    schema   = schema,
}

function _M.check_schema(conf)
    return core.schema.check(schema, conf)
end

local function read_metrics()
    local f = io.open(METRICS_FILE, "r")
    if not f then
        return 0, 0, 0, 0, 0, 0, 0
    end
    local content = f:read("*a")
    f:close()

    if not content or content == "" then
        return 0, 0, 0, 0, 0, 0, 0
    end

    local data = cjson.decode(content)
    if not data then
        return 0, 0, 0, 0, 0, 0, 0
    end

    return data.radius_packets_per_second or 0,
           data.total_packets or 0,
           data.desired_replicas or 0,
           data.avg_session_time_seconds or 0,
           data.last_session_time_seconds or 0,
           data.avg_introduced_latency_seconds or 0,
           data.last_introduced_latency_seconds or 0
end

-- Respond directly in access phase — no upstream needed.
function _M.access(conf, ctx)
    local pps, total, desired, avg_lat, last_lat, avg_intro, last_intro = read_metrics()

    local body = string.format([[
# HELP radius_packets_per_second Sliding-window RADIUS UDP PPS at APISIX
# TYPE radius_packets_per_second gauge
radius_packets_per_second %.2f
# HELP radius_packets_total Cumulative RADIUS packets counted
# TYPE radius_packets_total counter
radius_packets_total %d
# HELP radius_desired_replicas Desired aaa-server replicas from APISIX scaler
# TYPE radius_desired_replicas gauge
radius_desired_replicas %d
# HELP radius_avg_session_time_seconds Average session time (total latency observed at APISIX for RADIUS packets)
# TYPE radius_avg_session_time_seconds gauge
radius_avg_session_time_seconds %.3f
# HELP radius_last_session_time_seconds Last observed session time (latency) for a RADIUS packet
# TYPE radius_last_session_time_seconds gauge
radius_last_session_time_seconds %.3f
# HELP radius_avg_introduced_latency_seconds Average latency introduced by APISIX (session_time - upstream_first_byte_time)
# TYPE radius_avg_introduced_latency_seconds gauge
radius_avg_introduced_latency_seconds %.3f
# HELP radius_last_introduced_latency_seconds Last observed latency introduced by APISIX for a RADIUS packet
# TYPE radius_last_introduced_latency_seconds gauge
radius_last_introduced_latency_seconds %.3f
]], pps, total, desired, avg_lat, last_lat, avg_intro, last_intro)

    return core.response.exit(200, body, { ["Content-Type"] = "text/plain; charset=utf-8" })
end

return _M