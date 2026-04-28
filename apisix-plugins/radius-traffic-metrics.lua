-- ══════════════════════════════════════════════════════════════
-- APISIX Stream Plugin: radius-traffic-metrics (Multi-Cluster)
-- ══════════════════════════════════════════════════════════════
--
-- Tracks RADIUS UDP traffic, calculates PPS over a sliding
-- window, reads /cluster-registry/clusters.json, and scales
-- FreeRADIUS across ALL registered clusters proportionally.
--
-- Adding a new cluster:
--   1. Create kubeconfig Secret
--   2. Add entry to cluster-registry ConfigMap
--   3. Mount kubeconfig in APISIX deployment
--   4. The plugin auto-discovers new clusters within 30s
--
-- Metrics stored in ngx.shared.DICT:
--   total_packets       → lifetime counter
--   current_pps         → sliding window average
--   desired:<cluster>   → desired replicas per cluster
--   replicas:<cluster>  → current replicas per cluster
--   scale_error:<cluster> → last error message
-- ══════════════════════════════════════════════════════════════

local core      = require("apisix.core")
local cjson     = require("cjson.safe")
local ngx       = ngx
local ngx_now   = ngx.now
local fmt       = string.format
local DICT_NAME = "radius-traffic-metrics"
local REGISTRY  = "/cluster-registry/clusters.json"
local plugin_name = "radius-traffic-metrics"

local schema = {
    type = "object",
    properties = {
        window_seconds     = { type = "integer", minimum = 5, maximum = 300, default = 60 },
        scale_up_threshold = { type = "integer", minimum = 1, default = 170 },
        min_replicas       = { type = "integer", minimum = 1, default = 3 },
        max_replicas       = { type = "integer", minimum = 1, default = 10 },
    },
}

local _M = {
    version  = 0.3,
    priority = 1000,
    name     = plugin_name,
    schema   = schema,
}


-- ── Helpers ──

local function get_dict()
    local dict = ngx.shared[DICT_NAME]
    if not dict then
        core.log.error("shared dict '", DICT_NAME, "' not found")
        return nil
    end
    return dict
end

local function incr(dict, key, value)
    local newval, err = dict:incr(key, value, 0)
    if not newval then
        core.log.error("failed to incr '", key, "': ", err)
        return 0
    end
    return newval
end

local function bucket_key(ts)
    return "bucket:" .. tostring(math.floor(ts))
end


-- ── Cluster registry (auto-refreshed every 30s) ──

local _registry_cache = nil
local _registry_mtime = 0

local function load_cluster_registry()
    local now = ngx_now()
    if _registry_cache and (now - _registry_mtime) < 30 then
        return _registry_cache
    end

    local f = io.open(REGISTRY, "r")
    if not f then
        core.log.error("Cannot read cluster registry: ", REGISTRY)
        return _registry_cache
    end
    local data = f:read("*a")
    f:close()

    local parsed, err = cjson.decode(data)
    if not parsed then
        core.log.error("Failed to parse cluster registry: ", err)
        return _registry_cache
    end

    _registry_cache = parsed
    _registry_mtime = now
    core.log.info(fmt("Loaded cluster registry: %d clusters",
                      #(parsed.clusters or {})))
    return parsed
end


-- ── Auth: read token from kubeconfig or in-cluster SA ──

local function get_cluster_auth(cluster)
    if cluster.use_in_cluster_auth then
        local f = io.open("/var/run/secrets/kubernetes.io/serviceaccount/token", "r")
        if not f then return nil, "cannot read SA token" end
        local token = f:read("*a"); f:close()
        return { token = token, api_server = "https://kubernetes.default.svc" }
    end

    local kc_path = cluster.kubeconfig_path
    if not kc_path then return nil, "no kubeconfig_path" end

    local f = io.open(kc_path, "r")
    if not f then return nil, "cannot read: " .. kc_path end
    local data = f:read("*a"); f:close()

    local token = data:match("token:%s*([^\n]+)")
    if not token then return nil, "no token in kubeconfig" end

    token = token:gsub("^%s+", ""):gsub("%s+$", "")
    return { token = token, api_server = cluster.api_server }
end


-- ── Scale a single cluster ──

local function scale_cluster(cluster, desired_replicas, dict)
    local name = cluster.name
    local dict_key = "replicas:" .. name
    local current = dict:get(dict_key) or cluster.min_replicas

    local min_r = cluster.min_replicas or 2
    local max_r = cluster.max_replicas or 10
    if desired_replicas < min_r then desired_replicas = min_r end
    if desired_replicas > max_r then desired_replicas = max_r end

    if desired_replicas == current then return end

    -- Cooldown
    local cooldown_key = "cooldown:" .. name
    local last_scale = dict:get(cooldown_key) or 0
    if (ngx_now() - last_scale) < 30 then return end

    local auth, err = get_cluster_auth(cluster)
    if not auth then
        core.log.error(fmt("[%s] Auth failed: %s", name, err))
        dict:set("scale_error:" .. name, err)
        return
    end

    local http = require("resty.http")
    local httpc = http.new()
    httpc:set_timeout(5000)

    local ns = cluster.namespace or "radius-system"
    local dep = cluster.deployment or "freeradius"
    local url = fmt("%s/apis/apps/v1/namespaces/%s/deployments/%s/scale",
                    auth.api_server, ns, dep)

    local res, req_err = httpc:request_uri(url, {
        method = "PATCH",
        body = fmt('{"spec":{"replicas":%d}}', desired_replicas),
        headers = {
            ["Content-Type"]  = "application/merge-patch+json",
            ["Authorization"] = "Bearer " .. auth.token,
        },
        ssl_verify = false,
    })

    if not res then
        core.log.error(fmt("[%s] K8s API error: %s", name, req_err))
        dict:set("scale_error:" .. name, req_err)
        return
    end

    if res.status == 200 or res.status == 201 then
        core.log.warn(fmt("[%s] ✅ Scaled %s/%s: %d → %d",
                          name, ns, dep, current, desired_replicas))
        dict:set(dict_key, desired_replicas)
        dict:set(cooldown_key, ngx_now())
        dict:set("scale_error:" .. name, nil)
    else
        local msg = fmt("HTTP %d", res.status)
        core.log.error(fmt("[%s] Scale failed: %s", name, msg))
        dict:set("scale_error:" .. name, msg)
    end
end


-- ════════════════════════════════════════════════════════
-- Phase: preread
-- ════════════════════════════════════════════════════════
function _M.preread(conf, ctx)
    local dict = get_dict()
    if not dict then return end

    local now = ngx_now()
    local ts  = math.floor(now)

    incr(dict, "total_packets", 1)
    incr(dict, "active_connections", 1)

    local bkey = bucket_key(ts)
    incr(dict, bkey, 1)
    dict:expire(bkey, 300)
    dict:set("last_packet_time", now)
end


-- ════════════════════════════════════════════════════════
-- Phase: log (PPS calculation + multi-cluster scaling)
-- ════════════════════════════════════════════════════════
function _M.log(conf, ctx)
    local dict = get_dict()
    if not dict then return end

    local val = dict:incr("active_connections", -1, 0)
    if val and val < 0 then dict:set("active_connections", 0) end

    -- PPS sliding window
    local now = math.floor(ngx_now())
    local window = conf.window_seconds or 60
    local total_in_window = 0
    for i = 0, window - 1 do
        local count = dict:get(bucket_key(now - i))
        if count then total_in_window = total_in_window + count end
    end

    local current_pps = total_in_window / window
    dict:set("current_pps", current_pps)
    dict:set("packets_in_window", total_in_window)

    -- Load cluster registry
    local registry = load_cluster_registry()
    if not registry or not registry.clusters then return end

    local threshold = (registry.global and registry.global.scale_up_threshold_pps)
                      or conf.scale_up_threshold or 170
    dict:set("scale_threshold_pps", threshold)

    local num_clusters = #registry.clusters
    local total_weight = 0
    for _, c in ipairs(registry.clusters) do
        total_weight = total_weight + (c.weight or 1)
    end

    local total_desired = math.ceil(current_pps / threshold)
    dict:set("total_desired_replicas", total_desired)
    dict:set("cluster_count", num_clusters)

    -- Distribute and scale each cluster
    for _, cluster in ipairs(registry.clusters) do
        local weight = (cluster.weight or 1) / total_weight
        local cluster_desired = math.ceil(total_desired * weight)
        dict:set("desired:" .. cluster.name, cluster_desired)
        scale_cluster(cluster, cluster_desired, dict)
    end
end


function _M.check_schema(conf)
    return core.schema.check(schema, conf)
end


return _M
