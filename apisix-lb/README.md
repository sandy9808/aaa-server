# APISIX RADIUS Load Balancer

Single-IP UDP load balancer for FreeRADIUS pods using APISIX stream proxy.

## Architecture

```
TRex (500 TPS)
     │
     ▼ UDP:1813
┌─────────────────────────────────────┐
│  APISIX (hostNetwork: true)         │
│  Listens: [::]:1813                 │
│  Plugin: radius-lb.lua              │
│    → Redis lookup (client_ip:port)  │
│    → Sticky routing to backend      │
└──────┬──────────────┬───────────────┘
       │              │
       ▼              ▼
┌─────────────┐ ┌─────────────┐
│ FreeRADIUS-1│ │ FreeRADIUS-2│  ← SR-IOV pods
│ :1813       │ │ :1813       │
└─────────────┘ └─────────────┘
```

## Helm (recommended)

```bash
helm upgrade --install radius ../helm/radius-apisix -n radius-lb --create-namespace
# Scale backends + keep Redis ip_list in sync:
helm upgrade --install radius ../helm/radius-apisix -n radius-lb \
  --set freeradiusBackend.autoscaling.enabled=true \
  --set backendRegistry.sync.enabled=true
```

See [../helm/radius-apisix/README.md](../helm/radius-apisix/README.md).

## Deployment Order (raw YAML)

```bash
# 1. Deploy Redis (backend IP registry)
oc apply -f templates/01-redis.yaml

# 2. Deploy APISIX LB
oc apply -f templates/02-apisix-config.yaml
oc apply -f templates/03-radius-lb-plugin.yaml
oc apply -f templates/04-apisix-route.yaml
oc apply -f templates/05-apisix-deployment.yaml
oc apply -f templates/06-apisix-service.yaml

# 3. Register FreeRADIUS backend IPs in Redis
./scripts/register-backends.sh

# 4. Prewarm the LB with a low-rate test
./scripts/prewarm-lb.sh

# 5. Run full 500 TPS test via TRex
python3 ../trex/trex_radius_runner.py \
  --target <APISIX_LB_IP> \
  --dst-mac <GATEWAY_MAC>
```
