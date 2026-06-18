-- HTTP plugin exposing /radius/metrics in Prometheus format for Grafana.

local core = require("apisix.core")

local plugin_name = "radius-metrics-endpoint"

local schema = {
    type = "object",
    properties = {
        uri = { type = "string", default = "/radius/metrics" },
    },
}

local _M = {
    version  = 0.1,
    priority = 15,
    name     = plugin_name,
    schema   = schema,
}

function _M.check_schema(conf)
    return core.schema.check(schema, conf)
end

function _M.api()
    return {
        {
            methods = { "GET" },
            uri     = "/radius/metrics",
            handler = function()
                local dict = ngx.shared.radius_metrics
                local pps = dict:get("radius_packets_per_second") or 0
                local total = dict:get("total_packets") or 0
                local desired = dict:get("desired_replicas") or 0

                local body = string.format([[
# HELP radius_packets_per_second Sliding-window RADIUS UDP PPS at APISIX
# TYPE radius_packets_per_second gauge
radius_packets_per_second %.2f
# HELP radius_packets_total Cumulative RADIUS packets counted
# TYPE radius_packets_total counter
radius_packets_total %d
# HELP radius_desired_replicas Desired radius-proxy replicas from APISIX scaler
# TYPE radius_desired_replicas gauge
radius_desired_replicas %d
]], pps, total, desired)

                return 200, { ["Content-Type"] = "text/plain; charset=utf-8" }, body
            end,
        },
    }
end

return _M