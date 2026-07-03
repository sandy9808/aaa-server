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

local function emit_access_line(ctx, phase)
    local var = (ctx and ctx.var) or ngx.var or {}
    local session_time = tonumber(var.session_time) or 0
    local upstream_first = tonumber(var.upstream_first_byte_time) or 0
    local introduced = math.max(0, session_time - upstream_first)

    -- Only compute "meaningful" introduced latency in log phase.
    -- In preread, upstream vars are not populated yet.
    local show_introduced = (phase == "log") and introduced or 0

    io.stdout:write(string.format(
        "RADIUS stream access | phase=%s | client=%s | upstream=%s | status=%s | session_time=%ss | upstream_connect=%ss | upstream_first_byte=%ss | introduced_latency=%ss | bytes_sent=%s | bytes_received=%s\n",
        phase or "?",
        var.remote_addr or "-",
        var.upstream_addr or "-",
        var.status or "-",
        var.session_time or "-",
        var.upstream_connect_time or "-",
        var.upstream_first_byte_time or "-",
        string.format("%.3f", show_introduced),
        var.bytes_sent or "-",
        var.bytes_received or "-"
    ))
    io.stdout:flush()
end

function _M.preread(conf, ctx)
    -- We log here because for UDP the normal log phase often doesn't fire reliably.
    -- But upstream timing variables are not available yet in preread.
    emit_access_line(ctx, "preread")
end

function _M.log(conf, ctx)
    -- This is where full timing (including upstream) should be available.
    emit_access_line(ctx, "log")
end

function _M.check_schema(conf)
    return true
end

return _M