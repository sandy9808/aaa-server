# IoT AAA Proxy

RADIUS accounting proxy with support for secure RadSec (stunnel + socat) for outgoing connections to enterprise APNs, Kafka for event bus, and Phase 2 features for CDR and HTTPS/REST.

## Features

- 3GPP compliance for session and event based accounting (2.3, 2.4)
- CDR generation with correlation (2.7)
- Multi endpoint distribution with RADIUS and HTTPS (2.8)
- mTLS with stunnel using self-signed certs via Secrets (separate for server and client)
- IPv6 support

## Data Flow

The accounting data flows as follows:

- Source sends UDP to APISIX LB
- APISIX forwards to aaa-server
- FreeRADIUS in aaa-server proxies to local UDP
- socat converts UDP to TCP
- stunnel client initiates mTLS to enterprise pod
- stunnel server in enterprise accepts mTLS, forwards to socat
- socat converts to UDP for local FreeRADIUS in enterprise pod

See architecture.md for details.

## Usage

helm install -f my-values.yaml --set namespace=... 

See deployment-guide.md for details.

## Branch

This is the dev branch with stunnel/socat mTLS support.

