-- HTTP plugin exposing /radius/metrics in Prometheus format for Grafana.
-- Reads metrics from /tmp/radius_metrics.json written by the stream plugin.
-- This bridges the stream/http shared dict isolation in OpenResty.

local core = require("apisix.core")
local cjson = require("cjson.safe")

local plugin_name = "radius-metrics-endpoint"

local METRICS_FILE = "/tmp/radius_metrics.json"

local schema = {
    type = "object",
    properties = {
        uri = { type = "string", default = "/radius/metrics" },
    },
}

local _M = {
    version  = 0.2,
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
        return 0, 0, 0
    end
    local content = f:read("*a")
    f:close()

    if not content or content == "" then
        return 0, 0, 0
    end

    local data = cjson.decode(content)
    if not data then
        return 0, 0, 0
    end

    return data.radius_packets_per_second or 0,
           data.total_packets or 0,
           data.desired_replicas or 0
end

function _M.api()
    return {
        {
            methods = { "GET" },
            uri     = "/radius/metrics",
            handler = function()
                local pps, total, desired = read_metrics()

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
]], pps, total, desired)

                return 200, { ["Content-Type"] = "text/plain; charset=utf-8" }, body
            end,
        },
    }
end

return _M