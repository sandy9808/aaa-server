-- ══════════════════════════════════════════════════════════════
-- APISIX HTTP Plugin: radius-metrics-endpoint
-- ══════════════════════════════════════════════════════════════
--
-- Exposes a /radius/metrics HTTP endpoint that serves
-- Prometheus-formatted metrics from the stream plugin's
-- ngx.shared.DICT counters.
--
-- This endpoint is scraped by Prometheus for observability.
-- for auto-scaling decisions.
--
-- Placement: Mount into APISIX container at:
--   /usr/local/apisix/apisix/plugins/radius-metrics-endpoint.lua
--
-- Registration in config.yaml:
--   plugins:
--     - radius-metrics-endpoint
--
-- HTTP Route to expose:
--   curl -X PUT http://apisix-admin:9180/apisix/admin/routes/metrics \
--     -H "X-API-KEY: ..." \
--     -d '{"uri":"/radius/metrics","plugins":{"radius-metrics-endpoint":{}}}'
-- ══════════════════════════════════════════════════════════════

local core     = require("apisix.core")
local ngx      = ngx
local fmt      = string.format

local DICT_NAME = "radius-traffic-metrics"
local plugin_name = "radius-metrics-endpoint"

local schema = {
    type = "object",
    properties = {},
}

local _M = {
    version  = 0.1,
    priority = 500,
    name     = plugin_name,
    schema   = schema,
}


function _M.access(conf, ctx)
    local dict = ngx.shared[DICT_NAME]
    if not dict then
        core.response.exit(500, "shared dict not initialized")
        return
    end

    -- ── Read all metrics from shared dict ──
    local total_packets     = dict:get("total_packets") or 0
    local active_conns      = dict:get("active_connections") or 0
    local current_pps       = dict:get("current_pps") or 0
    local packets_in_window = dict:get("packets_in_window") or 0
    local desired_replicas  = dict:get("desired_replicas") or 0
    local last_packet_time  = dict:get("last_packet_time") or 0
    local scale_threshold   = dict:get("scale_threshold_pps") or 170
    local current_replicas  = dict:get("current_k8s_replicas") or 0

    -- ── Build Prometheus exposition format ──
    local metrics = {
        "# HELP radius_packets_total Total RADIUS accounting packets received",
        "# TYPE radius_packets_total counter",
        fmt("radius_packets_total %d", total_packets),
        "",
        "# HELP radius_active_connections Currently active RADIUS UDP connections",
        "# TYPE radius_active_connections gauge",
        fmt("radius_active_connections %d", active_conns),
        "",
        "# HELP radius_packets_per_second Current RADIUS packet rate (sliding window avg)",
        "# TYPE radius_packets_per_second gauge",
        fmt("radius_packets_per_second %.2f", current_pps),
        "",
        "# HELP radius_packets_in_window Total packets in the current sliding window",
        "# TYPE radius_packets_in_window gauge",
        fmt("radius_packets_in_window %d", packets_in_window),
        "",
        "# HELP radius_desired_replicas Desired FreeRADIUS pod replicas based on traffic",
        "# TYPE radius_desired_replicas gauge",
        fmt("radius_desired_replicas %d", desired_replicas),
        "",
        "# HELP radius_current_replicas Current FreeRADIUS pod replicas (if K8s scaling enabled)",
        "# TYPE radius_current_replicas gauge",
        fmt("radius_current_replicas %d", current_replicas),
        "",
        "# HELP radius_scale_threshold_pps PPS threshold per pod for scaling decisions",
        "# TYPE radius_scale_threshold_pps gauge",
        fmt("radius_scale_threshold_pps %d", scale_threshold),
        "",
        "# HELP radius_last_packet_timestamp Unix timestamp of last received RADIUS packet",
        "# TYPE radius_last_packet_timestamp gauge",
        fmt("radius_last_packet_timestamp %.3f", last_packet_time),
        "",
    }

    -- ── Per-second bucket breakdown (last 60 seconds) ──
    local now = math.floor(ngx.now())
    table.insert(metrics, "# HELP radius_bucket_packets Packets per 1-second bucket")
    table.insert(metrics, "# TYPE radius_bucket_packets gauge")
    for i = 0, 59 do
        local ts = now - i
        local bkey = "bucket:" .. tostring(ts)
        local count = dict:get(bkey) or 0
        if count > 0 then
            table.insert(metrics,
                fmt('radius_bucket_packets{timestamp="%d",age="%d"} %d', ts, i, count))
        end
    end

    -- ── Respond with Prometheus text format ──
    ngx.header["Content-Type"] = "text/plain; version=0.0.4; charset=utf-8"
    ngx.say(table.concat(metrics, "\n"))
    ngx.exit(200)
end


function _M.check_schema(conf)
    return core.schema.check(schema, conf)
end


return _M
