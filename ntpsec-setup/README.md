# NTPsec / NTS Server (Chrony + NTS) Kubernetes Deployment

This deploys a **Network Time Security (NTS)** capable time server using Chrony (not the ntpsec daemon). It acts as an NTS server so clients can do authenticated time sync.

## Key Points

- **NTS Key Exchange**: TCP 4460 (TLS)
- **Actual time samples**: UDP 123 (this port is **mandatory** even when using NTS)
- Server certificate + key is mounted from the `my-tls-cert` Secret (in `freeradius` namespace)
- Clients must trust the cert via `ntstrustedcerts`

**Critical**: Closing UDP 123 will break time synchronization on clients. NTS-KE succeeds on 4460, but the actual authenticated NTP packets still use UDP 123.

## Manifests

| File                        | Purpose |
|-----------------------------|---------|
| `deploy.yaml`               | Deployment + container using custom chrony NTS image |
| `ntpsec-config.yaml`        | Startup script that generates chrony.conf + enables `ntsserverkey` / `ntsservercert` |
| `ntpsec-internal-service.yaml` | ClusterIP `ntpsec-server` (for in-cluster clients, avoids LB hairpin) |
| `ntpsec-ipv4.yaml`          | External LoadBalancer (IPv4) exposing 123/UDP + 4460/TCP |
| `ntpsec-ipv6.yaml`          | External LoadBalancers (IPv6) - split UDP and TCP services sharing IP |
| `network-policy.yaml`       | Allows ingress on 123/UDP and 4460/TCP to the pods |
| `tls-cert-jio-indradhanus-com.yaml` | The TLS Secret (`my-tls-cert`) containing server cert + key |

## Deploy

```bash
kubectl apply -f .
```

## Client Config Example (Chrony)

```conf
server time.jio.indradhanus.com iburst nts
ntstrustedcerts /path/to/tls.crt
nocerttimecheck 1
```

For in-cluster test pods, prefer `server ntpsec-server iburst nts` (uses the internal Service).

## Important Notes

- You must distribute the `tls.crt` (or a CA) to all NTS clients.
- UDP 123 **must** be reachable from clients.
- The server itself syncs upstream without NTS (see NTP_SERVERS env in deploy.yaml).

## Image

Uses a custom image based on `cturra/ntp` (chrony) with added openssl + startup script that turns it into an NTS server.

## References
- Chrony NTS: https://chrony-project.org/doc/devel/nts.html
- [How NTS works: Key exchange on TLS, then NTP over UDP with cookies](https://blog.apnic.net/2019/11/08/network-time-security-new-ntp-authentication-mechanism/)
