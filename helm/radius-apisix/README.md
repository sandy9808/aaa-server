# Helm chart: APISIX RADIUS UDP load balancer

This chart packages the same components as [`apisix-lb/`](../apisix-lb/) with **scalability-focused** options.

## Install

```bash
helm upgrade --install radius ./helm/radius-apisix -n radius-lb --create-namespace
```

Override images (e.g. corporate mirror):

```bash
helm upgrade --install radius ./helm/radius-apisix -n radius-lb \
  --set apisix.image.repository=devopsartifact.jio.com/.../apisix \
  --set apisix.image.tag=3.11
```

## Scalability

| Problem | Mitigation in chart |
|--------|---------------------|
| FreeRADIUS pods saturated | Raise `freeradiusBackend.resources` and `freeradiusBackend.radiusdThreadPool.maxServers` |
| Need elastic backends | `freeradiusBackend.autoscaling.enabled=true` (CPU-based HPA; requires metrics-server) |
| HPA adds pods but Redis `ip_list` stale | `backendRegistry.sync.enabled=true` (CronJob re-pushes pod IPs every 2 minutes) |
| Single APISIX bottleneck | Set `apisix.hostNetwork=false`, `apisix.replicas: 2+`, keep `service.apisixLb.externalTrafficPolicy=Local` where supported |
| Redis OOM under many sticky keys | Increase `redis.resources` and `redis.maxmemory` |

After install or scale events, run `apisix-lb/scripts/register-backends.sh` once (set `NAMESPACE` to your release namespace), or rely on the CronJob sync.

## MetalLB

```bash
helm upgrade --install radius ./helm/radius-apisix -n radius-lb \
  --set metallb.enabled=true \
  --set metallb.addresses='{2405:200:5f02:a392:cafe::100/128}'
```

## Values reference

See [`values.yaml`](values.yaml) for defaults and comments.
