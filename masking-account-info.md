# Accounting PII Masking (aaa-server level)

Subscriber and network identifiers are redacted at the **aaa-server** (FreeRADIUS `update request`) before writing detail logs or publishing to Kafka via `rlm_kafka`.

This ensures masked values are present in aaa-server logs, the Kafka topic `radius-accounting-events`, and all enterprise consumers (log / sinks). APN (`Called-Station-Id`) is preserved. See values `kafka.enterpriseMasking`.

---

## Problem

Accounting events carry PII and network identifiers:

| Field | Example | Sensitivity |
|-------|---------|-------------|
| `User-Name` | `915753253000087@OLA.Electric` | MSISDN / subscriber |
| `Calling-Station-Id` | `915753253000087` | MSISDN |
| `NAS-IP-Address` | `10.244.0.138` | Infra IP (often APISIX pod via proxy) |
| `NAS-IPv6-Address` | `2405:200:350:eeee:...` | PGW location |
| `Framed-IP-Address` | `10.85.0.235` | Subscriber IP |

Enterprise partners consume filtered events and log them to stdout (`kubectl logs`). Those logs should not expose raw subscriber data, while the internal hot path (`aaa-server`, Kafka) stays unchanged.

---

## Design: mask once at aaa-server (affects logs + Kafka + sinks)

```
aaa-server (update request { User-Name := "xxxxx", ... } before kafka + detail)
  → detail logs (masked)
  → Kafka topic radius-accounting-events (masked JSON)
  → enterprise APN pods (consume already-masked data)
      → log sink / http/https sinks / radius replay (all masked)
```

Masking is done in FreeRADIUS config on aaa-server (see `helm/radius-apisix/templates/kafka/aaa-server-config.yaml` accounting section) so that:

- aaa-server stdout/detail uses redacted values
- rlm_kafka publishes masked JSON
- Kafka retains masked records
- All consumers and REST egress see only masked (APN stays clear for routing)

This matches the requirement to implement masking at the aaa-server configurations (not stdout-only).

### What stays unmasked?

| Field | Reason |
|-------|--------|
| `Called-Station-Id` | APN label (needed for filtering and routing in consumers) |
| `Acct-Session-Id` / `Acct-Unique-Session-Id` | Session correlation + CDR |
| `Acct-Session-Time`, input/output octets | Usage / billing metrics |
| Other 3GPP VSAs not listed in masking | Full event data for CDRs |

---

## Implementation (aaa-server)

### 1. Helm values — `kafka.enterpriseMasking`

**File:** `helm/radius-apisix/values.yaml`

```yaml
kafka:
  enterpriseMasking:
    enabled: true
    userName:
      enabled: true
      replacement: "xxxxx"
    callingStationId:
      enabled: true
      replacement: "xxxxx"
    nasIpAddress:
      enabled: true
      replacement: "0.0.0.0"
    nasIpv6Address:
      enabled: true
      replacement: "::"
    framedIpAddress:
      enabled: true
      replacement: "0.0.0.0"
```

Each field can be toggled independently while `enterpriseMasking.enabled` is `true`.

### 2. Applied in aaa-server FreeRADIUS config (before kafka + detail)

**File:** `helm/radius-apisix/templates/kafka/aaa-server-config.yaml`

```freeradius
accounting {
    update request {
        User-Name := "xxxxx"
        Calling-Station-Id := "xxxxx"
        ...
    }
    detail
    kafka
    ...
}
```

Masking happens early in the accounting section so both local detail logs and the `rlm_kafka` JSON message use the replacements.

### 3. Enterprise consumers

Enterprise pods (and sinks) receive already-masked records. `format-accounting-detail.sh` is retained for formatting in sinks but the primary redaction is upstream. Consume scripts note "data is masked at aaa-server level".

ConfigMap annotations include checksum so changes to masking settings roll pods.

---

## Before and after (aaa-server + downstream)

### `aaa-server` (and Kafka) — masked at source

```
User-Name = "xxxxx"
NAS-IP-Address = 0.0.0.0
Framed-IP-Address = 0.0.0.0
Called-Station-Id = "OLA.Electric"   # preserved
```

### Enterprise consumers / sinks — see masked values

Same redacted values (APN clear). No additional masking step at consumer for the core fields.

---

## Configuration examples

### Disable enterprise masking

```bash
helm upgrade radius helm/radius-apisix -n freeradius \
  --reuse-values \
  --set kafka.enterpriseMasking.enabled=false
```

### Mask only subscriber identity

```bash
helm upgrade radius helm/radius-apisix -n freeradius \
  --reuse-values \
  --set kafka.enterpriseMasking.nasIpAddress.enabled=false \
  --set kafka.enterpriseMasking.nasIpv6Address.enabled=false \
  --set kafka.enterpriseMasking.framedIpAddress.enabled=false
```

### Minikube umbrella chart

```yaml
radius-apisix:
  kafka:
    enterpriseMasking:
      enabled: true
```

---

## Verify

```bash
PPS=10 REPEAT=1 ./minikube-helm-charts/run-radius-load.sh

# aaa-server logs and Kafka JSON: masked (per config)
kubectl logs -n freeradius deploy/aaa-server --tail=15 | grep -E 'User-Name|Calling-Station'

# enterprise: masked values (APN preserved)
kubectl logs -n freeradius deploy/ola-electric-data --tail=15 | grep -E 'User-Name|Called-Station-Id'

# confirm no raw MSISDN in logs after masking
kubectl logs -n freeradius deploy/aaa-server | grep -c '915753253000087' || echo "0 (expected with masking on)"
```

---

## Data flow

```mermaid
flowchart LR
  AAA[aaa-server<br/>update request masks<br/>+ kafka module] --> KAFKA[Kafka topic<br/>masked JSON]
  KAFKA --> OLA[ola-electric-data + sinks]
  KAFKA --> ATH[ather-motors-data + sinks]
  KAFKA --> JIO[jiociot2-data + sinks]
  OLA --> OUT[masked logs / REST]
```

---

## Files

| File | Role |
|------|------|
| `helm/radius-apisix/values.yaml` | `kafka.enterpriseMasking` defaults |
| `helm/radius-apisix/templates/kafka/aaa-server-config.yaml` | `update request` masking + kafka |
| `helm/radius-apisix/files/kafka/format-accounting-detail.sh` | Formatting helpers (secondary) |
| `helm/radius-apisix/templates/kafka/enterprise-consumers.yaml` | Consumer + sinks (consume masked) |

---

## Limitations / notes

- Masking affects aaa-server detail logs + Kafka + all consumers/sinks.
- `Called-Station-Id` (APN) is intentionally not masked (used for routing/fanout).
- For full fidelity internal use, you can disable via `kafka.enterpriseMasking.enabled=false` (then all fields flow clear).
- Masking is attribute replacement (not encryption). Use RBAC, network policies, TLS for Kafka etc for security.

---

## Related

| Doc | Purpose |
|-----|---------|
| [deployment-guide.md](deployment-guide.md) | Minikube and production deploy |
| [architecture.md](architecture.md) | End-to-end data flow |
| [minikube-helm-charts/README.md](minikube-helm-charts/README.md) | Local testing quick start |
| [changes_done_reference.md](changes_done_reference.md) | Delta log and FAQs |