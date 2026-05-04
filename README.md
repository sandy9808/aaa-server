# TRex RADIUS Load Generator — OpenShift / Kubernetes Deployment

Containerized TRex-based RADIUS Accounting traffic generator for load testing the APISIX RADIUS proxy architecture at 500 TPS. Manifests are built for **OpenShift** (with SCC bindings) and also work on vanilla Kubernetes.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    trex-system namespace                     │
│                                                             │
│  ServiceAccount: trex-sa                                    │
│  SCC Binding:    system:openshift:scc:privileged            │
│                                                             │
│  ┌───────────────────────────────────────────────────────┐  │
│  │  trex-radius-generator (Deployment / Job / Pod)       │  │
│  │  ┌─────────────┐  ┌─────────────────────────────────┐ │  │
│  │  │ TRex Server  │  │ RADIUS Runner (Python)          │ │  │
│  │  │ t-rex-64 -i  │  │ trex_radius_runner.py           │ │  │
│  │  │              │◄─┤ • 4 streams (OLA/Ather × S/S)   │ │  │
│  │  │ veth0/veth1  │  │ • Field Engine: IP/Port/ID rand │ │  │
│  │  └──────┬───────┘  │ • IPv6 + VLAN + HW checksum    │ │  │
│  │         │          └─────────────────────────────────┘ │  │
│  └─────────│─────────────────────────────────────────────┘  │
│            │ UDP/1813                                        │
└────────────│────────────────────────────────────────────────┘
             ▼
┌─────────────────────────────────────────────────────────────┐
│  FreeRADIUS Service (ClusterIP)  │  APISIX Gateway (prod)  │
│  10.104.149.76:1813              │  [IPv6]:1813             │
└─────────────────────────────────────────────────────────────┘
```

## Quick Start

### Prerequisites
- OpenShift 4.x cluster (or vanilla K8s) with **amd64** worker nodes
- `oc` or `kubectl` configured and logged in
- **cluster-admin** access (needed for SCC binding)
- FreeRADIUS or APISIX service already deployed

### Deploy

```bash
# Deploy as long-running Deployment
./trex/deploy-trex.sh apply

# Or run a one-shot load test Job
./trex/deploy-trex.sh job

# Or launch interactive pod for manual testing
./trex/deploy-trex.sh interactive

# Check status
./trex/deploy-trex.sh status

# Clean up
./trex/deploy-trex.sh delete
```

### Manual step-by-step (OpenShift)

```bash
oc apply -f trex/k8s/00-trex-namespace.yaml
oc apply -f trex/k8s/02-trex-rbac-scc.yaml     # SA + privileged SCC
oc apply -f trex/k8s/01-trex-config.yaml
oc apply -f trex/k8s/03-trex-scripts.yaml
oc apply -f trex/k8s/04-trex-entrypoint.yaml
oc apply -f trex/k8s/05-trex-deployment.yaml    # or 06-trex-job.yaml
```

## OpenShift-Specific Notes

| Concern | How it's handled |
|---------|-----------------|
| **SCC (SecurityContextConstraints)** | `trex-sa` ServiceAccount bound to `privileged` SCC via ClusterRoleBinding |
| **Root container** | `runAsUser: 0` at pod + container level (TRex requires root) |
| **Privileged mode** | `securityContext.privileged: true` + `capabilities.add: ["ALL"]` |
| **HugePages** | Removed from manifests — enable via MachineConfig if needed |
| **Architecture** | `nodeSelector: kubernetes.io/arch: amd64` (TRex image is x86_64 only) |
| **CLI** | Deploy script auto-detects `oc` vs `kubectl` |

## Configuration (Environment Variables)

| Variable | Default | Description |
|----------|---------|-------------|
| `TARGET_IP` | `10.104.149.76` | Target RADIUS service IP |
| `SRC_IP` | `2001:db8:1::1` | Source IPv6 base address |
| `SRC_MAC` | `00:00:dd:dd:00:01` | Source MAC address |
| `DST_MAC` | `36:ab:41:24:f5:9f` | Destination MAC address |
| `VLAN_ID` | `392` | 802.1Q VLAN tag |
| `TARGET_PPS` | `500` | Target packets per second |
| `DURATION` | `300` | Test duration in seconds |

Update these in the Deployment/Job YAML `env` section before applying.

## File Structure

```
trex/
├── deploy-trex.sh                  # One-click deploy (oc/kubectl)
├── trex_cfg.yaml                   # TRex server config (standalone ref)
├── trex_radius_runner.py           # RADIUS runner (standalone ref)
├── pcap_replay.sh                  # Alternative: PCAP replay approach
└── k8s/
    ├── 00-trex-namespace.yaml      # Namespace / OCP Project
    ├── 01-trex-config.yaml         # ConfigMap: trex_cfg.yaml
    ├── 02-trex-rbac-scc.yaml       # ServiceAccount + privileged SCC binding
    ├── 03-trex-scripts.yaml        # ConfigMap: runner Python script
    ├── 04-trex-entrypoint.yaml     # ConfigMap: start-trex.sh entrypoint
    ├── 05-trex-deployment.yaml     # Deployment + Service (long-running)
    ├── 06-trex-job.yaml            # Job (one-shot test)
    └── 07-trex-interactive.yaml    # Pod (manual/debug)
```

## Reference

- [TRex VM Manual](https://trex-tgn.cisco.com/trex/doc/trex_vm_manual.html)
- [TRex Docker Hub](https://hub.docker.com/u/trexcisco/)
- [OpenShift SCC Docs](https://docs.openshift.com/container-platform/latest/authentication/managing-security-context-constraints.html)
