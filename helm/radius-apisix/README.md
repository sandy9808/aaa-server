# Helm chart: APISIX RADIUS UDP load balancer + FreeRADIUS

## Prerequisites (manual)

Helm does **not** create the namespace or the workload ServiceAccount.

```bash
kubectl create namespace freeradius
kubectl create serviceaccount freeradius-sa -n freeradius
# OpenShift / RBAC: bind the SA to the SCC / role your platform requires.
```

Install (set SA name if yours differs):

```bash
helm upgrade --install radius ./helm/radius-apisix -n freeradius \
  --set serviceAccount.name=freeradius-sa
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components and deployment modes.
- [docs/TRAFFIC-FLOW.md](docs/TRAFFIC-FLOW.md) — TRex → Kubernetes → Redis → APISIX → FreeRADIUS path.

## Chart layout

| Path | Contents |
|------|----------|
| `templates/apisix/` | Redis, APISIX stream proxy, LB `Service` (type configurable), HPA/CronJob helpers |
| `templates/freeradius/` | **Full stack** from [`freeradius-deployment-file.yaml`](../../../freeradius-deployment-file.yaml): `radius-proxy`, `ola-electric-data`, `ather-motors-data`, TLS Secrets, ConfigMaps (under `files/freeradius/…`) |
| `files/freeradius/` | ConfigMap payloads extracted from that export (stunnel + FreeRADIUS site snippets) |

## Modes

| Values | Behaviour |
|--------|-----------|
| `freeradius.stack: true` (default) | Deploy production-style proxy + enterprise simulator pods; **disable** `freeradiusBackend` to avoid duplicate accounting |
| `freeradius.stack: false`, `freeradiusBackend.enabled: true` | Lightweight accounting-only pods for TRex / APISIX LB lab |

## Scalability

- **Simple backends**: `freeradiusBackend.autoscaling`, `backendRegistry.sync`, tune `freeradiusBackend.resources`.
- **Full stack**: scale `radius-proxy` / enterprise Deployments via `kubectl scale` or add HPA in a follow-up chart revision; keep Redis `ip_list` in sync (`BACKEND_APP=radius-proxy` for `register-backends.sh`).

## TLS

`templates/freeradius/certs-secrets.yaml` embeds dev certificates from the export. Replace with your own Secret or `stringData` in production.
