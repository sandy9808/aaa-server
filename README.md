# TRex RADIUS Load Generator — Kubernetes Deployment

Containerized TRex-based RADIUS Accounting traffic generator for load testing the APISIX RADIUS proxy architecture at 500 TPS.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    trex-system namespace                     │
│  ┌───────────────────────────────────────────────────────┐  │
│  │  trex-radius-generator (Deployment/Job/Interactive)   │  │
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
             │
             ▼
┌─────────────────────────────────────────────────────────────┐
│  FreeRADIUS Service (ClusterIP)  │  APISIX Gateway (prod)  │
│  10.104.149.76:1813              │  [IPv6]:1813             │
└─────────────────────────────────────────────────────────────┘
```

## Quick Start

### Prerequisites
- Kubernetes cluster with **amd64** nodes (TRex Docker image is x86_64 only)
- `kubectl` configured to target the cluster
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

### Configuration (Environment Variables)

| Variable | Default | Description |
|----------|---------|-------------|
| `TARGET_IP` | `10.104.149.76` | Target RADIUS service IP (ClusterIP or LB) |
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
├── deploy-trex.sh               # One-click deploy script
├── trex_cfg.yaml                 # TRex server config (standalone ref)
├── trex_radius_runner.py         # RADIUS runner script (standalone ref)
├── pcap_replay.sh                # Alternative: PCAP replay approach
└── k8s/
    ├── 00-trex-namespace.yaml    # trex-system namespace
    ├── 01-trex-config.yaml       # ConfigMap: trex_cfg.yaml
    ├── 02-trex-scripts.yaml      # ConfigMap: runner Python script
    ├── 03-trex-entrypoint.yaml   # ConfigMap: start-trex.sh entrypoint
    ├── 04-trex-deployment.yaml   # Deployment + Service (long-running)
    ├── 05-trex-job.yaml          # Job (one-shot test)
    └── 06-trex-interactive.yaml  # Pod (manual/debug)
```

## amd64 Requirement

The `trexcisco/trex` Docker image is **amd64 only**. The Kubernetes manifests include a `nodeSelector: kubernetes.io/arch: amd64` to prevent scheduling on ARM nodes.

- **arm64 minikube**: YAMLs will apply but pods stay `Pending`
- **amd64 prod cluster**: Pods will schedule and run normally

## Traffic Profile

- **Protocol**: RADIUS Accounting (Code 4, UDP 1813, IPv6)
- **Streams**: 4 (OLA-Start, OLA-Stop, Ather-Start, Ather-Stop)
- **Field Engine**: Randomized source IPv6, UDP port, RADIUS identifier
- **Checksum**: Hardware UDP checksum fix (mandatory for IPv6)
- **VSA**: Vendor 0x000028af (3GPP attributes)

## Reference

- [TRex VM Manual](https://trex-tgn.cisco.com/trex/doc/trex_vm_manual.html)
- [TRex Docker Hub](https://hub.docker.com/u/trexcisco/)
- [TRex STL Guide](https://trex-tgn.cisco.com/trex/doc/trex_stateless.html)
