-- Stream plugin: emit complete RADIUS UDP access logs (with upstream info) in the log phase.
-- We avoid emitting from preread because upstream_* and status variables are not populated yet.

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

local function emit_access_line(ctx, phase)
    local var = (ctx and ctx.var) or ngx.var or {}
    local session_time = tonumber(var.session_time) or 0
    local upstream_first = tonumber(var.upstream_first_byte_time) or 0
    local introduced = math.max(0, session_time - upstream_first)

    io.stdout:write(string.format(
        "RADIUS stream access | phase=%s | client=%s | upstream=%s | status=%s | session_time=%ss | upstream_connect=%ss | upstream_first_byte=%ss | introduced_latency=%ss | bytes_sent=%s | bytes_received=%s\n",
        phase or "?",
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
    -- Do not emit access log here. Upstream variables ($upstream_*, $status etc.)
    -- are not populated yet during preread for stream/UDP.
    -- Logging only in the log phase gives complete values for upstream, status,
    -- upstream_connect_time and upstream_first_byte_time.
end

function _M.log(conf, ctx)
    -- Full timing and upstream info is available here.
    emit_access_line(ctx, "log")
end

function _M.check_schema(conf)
    return true
end

return _M