-- Stream plugin: emit RADIUS UDP session lines to APISIX error log (kubectl logs).
-- Nginx stream access_log to stdout is unreliable for UDP in APISIX 3.x.

local plugin_name = "radius-stream-access-log"

local _M = {
    version  = 0.1,
    priority = 90,
    name     = plugin_name,
    schema   = {
        type = "object",
        properties = {},
    },
}

local function emit_access_line(ctx)
    local var = (ctx and ctx.var) or ngx.var or {}
    local session_time = tonumber(var.session_time) or 0
    local upstream_first = tonumber(var.upstream_first_byte_time) or 0
    local introduced = math.max(0, session_time - upstream_first)
    io.stdout:write(string.format(
        "RADIUS stream access | client=%s | upstream=%s | status=%s | session_time=%ss | upstream_connect=%ss | upstream_first_byte=%ss | introduced_latency=%ss | bytes_sent=%s | bytes_received=%s\n",
        var.remote_addr or "-",
        var.upstream_addr or "-",
        var.status or "-",
        var.session_time or "-",
        var.upstream_connect_time or "-",
        var.upstream_first_byte_time or "-",
        string.format("%.3f", introduced),
        var.bytes_sent or "-",
        var.bytes_received or "-"
    ))
    io.stdout:flush()
end

function _M.preread(conf, ctx)
    -- UDP stream log phase often never runs; preread fires per session/packet.
    emit_access_line(ctx)
end

function _M.log(conf, ctx)
    emit_access_line(ctx)
end

function _M.check_schema(conf)
    return true
end

return _M