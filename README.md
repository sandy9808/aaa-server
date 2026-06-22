# IoT AAA Proxy

RADIUS accounting proxy with support for secure RadSec (stunnel + socat) for outgoing connections to enterprise APNs, Kafka for event bus, and Phase 2 features for CDR and HTTPS/REST.

## Features

- 3GPP compliance for session and event based accounting (2.3, 2.4)
- CDR generation with correlation (2.7)
- Multi endpoint distribution with RADIUS and HTTPS (2.8)
- mTLS with stunnel using self-signed certs via Secrets (separate for server and client)
- IPv6 support

## Data Flow

The current data flow for accounting records is as follows (UDP to TCP conversion via socat, mTLS via stunnel):

1. Source (e.g., PGW or load generator) sends **UDP** Accounting-Request to apisix-radius-lb:1813.

2. APISIX forwards the UDP packet to aaa-server:1813 (UDP).

3. FreeRADIUS in aaa-server container receives it, processes (including Kafka publish + PII masking in request), and proxies the accounting packet to local UDP port (e.g., 18130) using the stunnel-out realm.

4. socat sidecar in aaa-server converts UDP to TCP: `socat UDP4-LISTEN:18130,fork TCP4:127.0.0.1:18131`

5. stunnel sidecar in aaa-server (client mode) takes the TCP, wraps in TLS (mTLS using client certs from mounted `stunnel-client-certs` Secret at /stunnel/client-certs), connects to the enterprise APN service (e.g. ola-electric-data.<ns>.svc:1813).

6. stunnel in the enterprise APN pod (server mode) accepts the TLS connection (mTLS using server certs from `stunnel-server-certs` Secret, requireCert=yes), converts back to TCP, forwards to local.

7. socat in enterprise pod converts TCP back to UDP: `socat TCP4-LISTEN:18132,fork UDP4:127.0.0.1:1813`

8. FreeRADIUS (or sinks) in the enterprise pod receives the UDP on 1813 and processes it (logs, http/https/radius sinks, further forwarding).

Stunnel configs use global `foreground = yes` / output (from main branch reference). Internal uses 127.0.0.1 + IPv4 for loopback reliability; external uses IPv6 capable listeners.

Kafka path is parallel for event distribution / CDR.

See architecture.md, deployment-guide.md and minikube-helm-charts/README.md for more.

## Usage

helm install -f my-values.yaml --set namespace=... 

See deployment-guide.md for details.

## Branch

This is the dev branch with stunnel/socat mTLS support.

See main branch for historical direct RadSec configs without Kafka.

