-- APISIX stream plugin: count RADIUS UDP packets and scale FreeRADIUS proxy.
-- No KEDA — APISIX is the sole autoscaler via in-cluster K8s API.
-- Metrics are written to a shared temp file so the HTTP endpoint can read them.

local core = require("apisix.core")
local http = require("resty.http")
local cjson = require("cjson.safe")

local plugin_name = "radius-traffic-metrics"

local METRICS_FILE = "/tmp/radius_metrics.json"

local schema = {
    type = "object",
    properties = {
        target_deployment = { type = "string", default = "aaa-server" },
        target_namespace  = { type = "string" },
        tps_per_replica   = { type = "number", default = 170 },
        min_replicas      = { type = "integer", default = 2 },
        max_replicas      = { type = "integer", default = 10 },
        scale_cooldown    = { type = "integer", default = 30 },
        window_seconds    = { type = "integer", default = 60 },
    },
}

local _M = {
    version  = 0.4,
    priority = 100,
    name     = plugin_name,
    schema   = schema,
}

-- Cached reference to the shared dict, resolved lazily once per worker.
local _dict_cache

local function get_dict()
    if _dict_cache then
        return _dict_cache
    end

    -- Primary: the dict we inject via stream_configuration_snippet
    local d = ngx.shared.radius_metrics
    if d then
        _dict_cache = d
        return d
    end

    -- Fallback: use a guaranteed APISIX stream dict so we never crash
    d = ngx.shared["worker-events-stream"]
    if d then
        core.log.warn("radius-traffic-metrics: radius_metrics dict NOT found, falling back to worker-events-stream")
        _dict_cache = d
        return d
    end

    return nil
end

-- Write metrics to a temp file so the HTTP endpoint plugin can read them.
-- This bridges the stream/http shared dict isolation in OpenResty.
local function write_metrics_file(pps, total, desired, avg_session_time, last_session_time, avg_introduced, last_introduced)
    local data = cjson.encode({
        radius_packets_per_second = pps,
        total_packets = total,
        desired_replicas = desired,
        avg_session_time_seconds = avg_session_time or 0,
        last_session_time_seconds = last_session_time or 0,
        avg_introduced_latency_seconds = avg_introduced or 0,
        last_introduced_latency_seconds = last_introduced or 0,
        timestamp = ngx.time(),
    })
    if not data then return end

    local f = io.open(METRICS_FILE, "w")
    if f then
        f:write(data)
        f:close()
    end
end

local function resolve_namespace(conf)
    if conf.target_namespace and conf.target_namespace ~= "" then
        return conf.target_namespace
    end
    local f = io.open("/var/run/secrets/kubernetes.io/serviceaccount/namespace", "r")
    if not f then
        return nil
    end
    local ns = f:read("*l")
    f:close()
    return ns
end

local function record_packet()
    local dict = get_dict()
    if not dict then return end

    local now = ngx.time()
    local bucket = dict:get("bucket") or now
    if now - bucket >= 1 then
        local prev_count = dict:get("count") or 0
        dict:set("prev_bucket", bucket)
        dict:set("prev_count", prev_count)
        dict:set("bucket", now)
        dict:set("count", 1)
    else
        dict:incr("count", 1, 0)
    end
    dict:incr("total_packets", 1, 0)
end

local function sliding_window_pps(conf)
    local dict = get_dict()
    if not dict then return 0 end

    local now = ngx.time()
    local samples = {}
    local win_sec = conf.window_seconds or 60
    for i = 0, win_sec - 1 do
        local t = now - i
        local key = "pps:" .. t
        local v = dict:get(key)
        if v then
            samples[#samples + 1] = v
        end
    end
    local current = dict:get("count") or 0
    dict:set("pps:" .. now, current, win_sec + 5)

    local total = current
    for _, v in ipairs(samples) do
        total = total + v
    end
    return total / win_sec
end

local function get_current_replicas(conf)
    local namespace = resolve_namespace(conf)
    if not namespace then
        return conf.min_replicas or 2
    end

    local httpc = http.new()
    httpc:set_timeout(5000)
    local token_path = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    local f = io.open(token_path, "r")
    if not f then
        return conf.min_replicas or 2
    end
    local token = f:read("*a")
    f:close()

    local host = os.getenv("KUBERNETES_SERVICE_HOST") or "kubernetes.default.svc"
    local port = os.getenv("KUBERNETES_SERVICE_PORT") or "443"
    local url = string.format(
        "https://%s:%s/apis/apps/v1/namespaces/%s/deployments/%s",
        host, port, namespace, conf.target_deployment or "aaa-server"
    )

    local res, err = httpc:request_uri(url, {
        method = "GET",
        headers = { Authorization = "Bearer " .. token },
        ssl_verify = false,
    })
    if not res or res.status ~= 200 then
        core.log.warn("scale: GET deployment failed: ", err or res and res.status)
        return conf.min_replicas or 2
    end
    local body = cjson.decode(res.body)
    return (body and body.spec and body.spec.replicas) or (conf.min_replicas or 2)
end

local function scale_deployment(conf, desired)
    local dict = get_dict()
    local namespace = resolve_namespace(conf)
    if not namespace then
        return
    end

    desired = math.max(conf.min_replicas or 2, math.min(conf.max_replicas or 10, desired))

    if dict then
        local last = dict:get("last_scale_time") or 0
        if ngx.time() - last < (conf.scale_cooldown or 30) then
            return
        end
    end

    local current = get_current_replicas(conf)
    if current == desired then
        return
    end

    local httpc = http.new()
    httpc:set_timeout(5000)
    local token_path = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    local f = io.open(token_path, "r")
    if not f then return end
    local token = f:read("*a")
    f:close()

    local host = os.getenv("KUBERNETES_SERVICE_HOST") or "kubernetes.default.svc"
    local port = os.getenv("KUBERNETES_SERVICE_PORT") or "443"
    local url = string.format(
        "https://%s:%s/apis/apps/v1/namespaces/%s/deployments/%s/scale",
        host, port, namespace, conf.target_deployment or "aaa-server"
    )

    local body = cjson.encode({
        spec = { replicas = desired }
    })
    local res, err = httpc:request_uri(url, {
        method = "PATCH",
        body = body,
        headers = {
            Authorization = "Bearer " .. token,
            ["Content-Type"] = "application/merge-patch+json",
        },
        ssl_verify = false,
    })
    if res and (res.status == 200 or res.status == 201) then
        if dict then
            dict:set("last_scale_time", ngx.time())
            dict:set("desired_replicas", desired)
        end
        core.log.warn("radius-scaler: ", current, " -> ", desired, " replicas")
    else
        core.log.warn("scale PATCH failed: ", err or res and res.status)
    end
end

function _M.preread(conf, ctx)
    record_packet()
end

function _M.log(conf, ctx)
    local dict = get_dict()
    if not dict then return end

    local pps = sliding_window_pps(conf)
    dict:set("radius_packets_per_second", pps)

    local total = dict:get("total_packets") or 0
    local desired_rep = dict:get("desired_replicas") or 0

    -- Record latency details for proxy-introduced latency visibility
    -- session_time = total time at APISIX
    -- upstream_first_byte_time = time until first byte from upstream (backend + RTT)
    -- introduced_latency ≈ session_time - upstream_first_byte_time (APISIX overhead)
    local session_time = tonumber(ngx.var.session_time or 0) or 0
    local upstream_first = tonumber(ngx.var.upstream_first_byte_time or 0) or 0
    local introduced = math.max(0, session_time - upstream_first)

    if session_time > 0 then
        dict:incr("latency_sum", session_time, 0)
        dict:incr("latency_count", 1, 0)
        dict:set("last_session_time", session_time)
    end

    if upstream_first > 0 then
        dict:incr("upstream_first_sum", upstream_first, 0)
        dict:incr("upstream_first_count", 1, 0)
        dict:set("last_upstream_first_byte", upstream_first)
    end

    if session_time > 0 then
        dict:incr("introduced_sum", introduced, 0)
        dict:incr("introduced_count", 1, 0)
        dict:set("last_introduced_latency", introduced)
    end

    local lat_sum = dict:get("latency_sum") or 0
    local lat_count = dict:get("latency_count") or 0
    local avg_lat = lat_count > 0 and (lat_sum / lat_count) or 0
    local last_lat = dict:get("last_session_time") or 0

    local intro_sum = dict:get("introduced_sum") or 0
    local intro_count = dict:get("introduced_count") or 0
    local avg_intro = intro_count > 0 and (intro_sum / intro_count) or 0
    local last_intro = dict:get("last_introduced_latency") or 0

    -- Write to temp file for the HTTP metrics endpoint to read
    write_metrics_file(pps, total, desired_rep, avg_lat, last_lat, avg_intro, last_intro)

    local desired = math.ceil(pps / (conf.tps_per_replica or 170))
    scale_deployment(conf, desired)
end

return _M