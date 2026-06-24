-- APISIX stream plugin: count RADIUS UDP packets and scale FreeRADIUS proxy.
-- No KEDA — APISIX is the sole autoscaler via in-cluster K8s API.

local core = require("apisix.core")
local http = require("resty.http")
local cjson = require("cjson.safe")

local plugin_name = "radius-traffic-metrics"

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
    version  = 0.2,
    priority = 100,
    name     = plugin_name,
    schema   = schema,
}

local function get_dict()
    local d = ngx.shared.radius_metrics
    if not d then
        d = ngx.shared["worker-events-stream"]
    end
    return d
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
    local now = ngx.time()
    local bucket = get_dict():get("bucket") or now
    if now - bucket >= 1 then
        local prev_count = get_dict():get("count") or 0
        get_dict():set("prev_bucket", bucket)
        get_dict():set("prev_count", prev_count)
        get_dict():set("bucket", now)
        get_dict():set("count", 1)
    else
        get_dict():incr("count", 1, 0)
    end
    get_dict():incr("total_packets", 1, 0)
end

local function sliding_window_pps(conf)
    local now = ngx.time()
    local samples = {}
    local win_sec = conf.window_seconds or 60
    for i = 0, win_sec - 1 do
        local t = now - i
        local key = "pps:" .. t
        local v = get_dict():get(key)
        if v then
            samples[#samples + 1] = v
        end
    end
    local current = get_dict():get("count") or 0
    get_dict():set("pps:" .. now, current, win_sec + 5)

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
    local namespace = resolve_namespace(conf)
    if not namespace then
        return
    end

    desired = math.max(conf.min_replicas or 2, math.min(conf.max_replicas or 10, desired))
    local last = get_dict():get("last_scale_time") or 0
    if ngx.time() - last < (conf.scale_cooldown or 30) then
        return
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
        get_dict():set("last_scale_time", ngx.time())
        get_dict():set("desired_replicas", desired)
        core.log.warn("radius-scaler: ", current, " -> ", desired, " replicas")
    else
        core.log.warn("scale PATCH failed: ", err or res and res.status)
    end
end

function _M.preread(conf, ctx)
    record_packet()
end

function _M.log(conf, ctx)
    local pps = sliding_window_pps(conf)
    get_dict():set("radius_packets_per_second", pps)

    local desired = math.ceil(pps / (conf.tps_per_replica or 170))
    scale_deployment(conf, desired)
end

return _M