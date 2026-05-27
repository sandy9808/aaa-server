# NTPsec Kubernetes Deployment

This directory contains Kubernetes manifests to deploy a secure **NTPsec** server using the `ardoin/ntpsec` Docker image. It is provided as an alternative or replacement to the standard `ntp-setup` which uses Chrony.

## Prerequisites
- A running Kubernetes cluster.
- Access to pull the `ardoin/ntpsec:latest` image.

## Overview of Manifests

1. **ntpsec-config.yaml**: A `ConfigMap` holding the `/etc/ntpsec/ntp.conf` file. By default, it syncs with `time.cloudflare.com` and `ntp.ubuntu.com`. You can configure Network Time Security (NTS) by uncommenting the relevant lines.
2. **deploy.yaml**: A `Deployment` object that runs the `ardoin/ntpsec` container. It mounts the config map and exposes UDP port 123.
3. **service.yaml**: A `LoadBalancer` service to expose your NTPsec server externally.

## How to Deploy

Apply the manifests to your Kubernetes cluster:

```bash
kubectl apply -f ntpsec-config.yaml
kubectl apply -f deploy.yaml
kubectl apply -f service.yaml
```

## Configuring a specific LoadBalancer IP

If you need the NTPsec server to bind to a specific external IP (like `49.44.219.77` used in the legacy setup), edit `service.yaml` and uncomment the `loadBalancerIP` field.

```yaml
spec:
  loadBalancerIP: '49.44.219.77'
```

## References
- [NTPsec Documentation](https://docs.ntpsec.org/latest/NTS-QuickStart.html)
- [NTPsec Docker Image (ardoin/ntpsec)](https://hub.docker.com/r/ardoin/ntpsec)
- [Mirrored Git Repo](https://github.com/rouing/docker-ntpsec/)
