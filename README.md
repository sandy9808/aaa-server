# IoT AAA Proxy — RADIUS 500 TPS

```
TRex → APISIX (UDP :1813) → radius-proxy → enterprise backends → Kafka (rlm_kafka)
```

Revert point: `git checkout base-pre-observability`

## Layout

| Path | Purpose |
|------|---------|
| `trex/trex_radius_runner.py` | PCAP-realistic 500 PPS load generator |
| `freeradius/rlm_kafka/` | [rlm_kafka](https://github.com/thebinary/rlm_kafka) — publishes accounting to Kafka |
| `freeradius/Dockerfile` | Builds FreeRADIUS + rlm_kafka module |
| `helm/radius-apisix/` | APISIX, FreeRADIUS stack, Kafka, Grafana |
| `scripts/deploy.sh` | Helm install |
| `ntpsec-setup/` | NTS time server (optional) |

## Deploy

```bash
# 1. Build FreeRADIUS image with rlm_kafka
./scripts/build-freeradius-kafka.sh
# push image to devopsartifact, then:

# 2. Install stack
./scripts/deploy.sh

# 3. Grafana
kubectl port-forward -n freeradius svc/radius-apisix-grafana 3000:3000
```

## TRex load test

```bash
python3 trex/trex_radius_runner.py \
  --profile-file trex/pcap_profile.json \
  --target <APISIX_VIP> --pps 500 --duration 300
```

Accounting records land in Kafka topic `radius-accounting-events` via rlm_kafka on the backend pods.