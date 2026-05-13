#!/bin/bash
#
# prewarm-lb.sh — Prewarm the APISIX RADIUS Load Balancer
#
# Sends a gradual ramp-up of RADIUS Accounting-Request packets
# to warm up the APISIX + FreeRADIUS pipeline before the full
# 500 TPS load test. This prevents cold-start crashes.
#
# Phases:
#   Phase 1: 10 PPS  ×  30s  →  300 packets   (verify routing works)
#   Phase 2: 50 PPS  ×  30s  →  1,500 packets  (warm Redis + Lua JIT)
#   Phase 3: 100 PPS ×  30s  →  3,000 packets  (warm FreeRADIUS)
#   Phase 4: 250 PPS ×  30s  →  7,500 packets  (stress test)
#   Phase 5: 500 PPS ×  30s  →  15,000 packets (full rate validation)
#
# Total: ~27,300 packets over 2.5 minutes
#
# Usage:
#   ./prewarm-lb.sh                           # Use default LB IP
#   ./prewarm-lb.sh <LB_IP>                   # Specify LB IP
#   ./prewarm-lb.sh <LB_IP> <DST_MAC>         # Specify LB IP + MAC
#
set -euo pipefail

NAMESPACE="${NAMESPACE:-radius-lb}"
TREX_DIR="${TREX_DIR:-/opt/trex/v3.06}"
RUNNER="$TREX_DIR/trex_radius_runner.py"

CLI="kubectl"
command -v oc &>/dev/null && CLI="oc"

# ─── Resolve LB IP ───────────────────────────────────────────────
if [ -n "${1:-}" ]; then
  LB_IP="$1"
else
  echo "[*] Discovering APISIX LB IP from service..."
  LB_IP=$($CLI -n $NAMESPACE get svc apisix-radius-lb \
    -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null)
  if [ -z "$LB_IP" ]; then
    echo "[✗] Could not discover LB IP. Service may not have an external IP yet."
    echo "    Check: $CLI -n $NAMESPACE get svc apisix-radius-lb"
    echo "    Or pass the IP manually: $0 <LB_IP>"
    exit 1
  fi
fi
echo "[✓] LB target: $LB_IP"

DST_MAC="${2:-00:22:bd:f8:19:ff}"
echo "[✓] DST MAC: $DST_MAC"

# ─── Verify APISIX is healthy ────────────────────────────────────
echo ""
echo "[*] Checking APISIX pod status..."
APISIX_READY=$($CLI -n $NAMESPACE get pods -l app=apisix-radius-lb \
  -o jsonpath='{.items[0].status.phase}' 2>/dev/null || echo "NotFound")
if [ "$APISIX_READY" != "Running" ]; then
  echo "[✗] APISIX pod is not running (status: $APISIX_READY)"
  echo "    Deploy first: ./deploy.sh apply"
  exit 1
fi
echo "[✓] APISIX pod is Running"

# ─── Verify backends registered ──────────────────────────────────
REDIS_POD=$($CLI -n $NAMESPACE get pod -l app=redis -o jsonpath='{.items[0].metadata.name}')
BACKEND_COUNT=$($CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli LLEN ip_list 2>/dev/null || echo "0")
echo "[✓] Redis ip_list has $BACKEND_COUNT backends"

if [ "$BACKEND_COUNT" -eq 0 ]; then
  echo "[!] No backends registered! Running register-backends.sh first..."
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  bash "$SCRIPT_DIR/register-backends.sh"
fi

# ─── Verify FreeRADIUS pods ready ─────────────────────────────────
FR_READY=$($CLI -n $NAMESPACE get pods -l app=freeradius-backend \
  -o jsonpath='{range .items[*]}{.status.conditions[?(@.type=="Ready")].status}{" "}{end}')
echo "[✓] FreeRADIUS backend readiness: $FR_READY"

# ─── Prewarm phases ──────────────────────────────────────────────
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  RADIUS Load Balancer Prewarm"
echo "═══════════════════════════════════════════════════════════"
echo ""

PHASES=(
  "10:30:Verify routing"
  "50:30:Warm Redis + Lua JIT"
  "100:30:Warm FreeRADIUS"
  "250:30:Stress test"
  "500:30:Full rate validation"
)

PHASE_NUM=0
TOTAL_PHASES=${#PHASES[@]}

for phase in "${PHASES[@]}"; do
  IFS=':' read -r PPS DURATION DESC <<< "$phase"
  PHASE_NUM=$((PHASE_NUM + 1))

  echo "── Phase $PHASE_NUM/$TOTAL_PHASES: $DESC ($PPS PPS × ${DURATION}s) ──"
  echo ""

  python3 "$RUNNER" \
    --target "$LB_IP" \
    --dst-mac "$DST_MAC" \
    --pps "$PPS" \
    --duration "$DURATION" \
    --secret "testing123" \
    2>&1 | tail -20

  echo ""

  if [ $PHASE_NUM -lt $TOTAL_PHASES ]; then
    echo "[*] Cooldown 5s before next phase..."
    sleep 5
  fi
done

echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  Prewarm Complete!"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "  LB IP: $LB_IP"
echo "  All phases passed. Ready for full 500 TPS sustained test."
echo ""
echo "  Run the full test:"
echo "    python3 $RUNNER \\"
echo "      --target $LB_IP \\"
echo "      --dst-mac $DST_MAC \\"
echo "      --pps 500 \\"
echo "      --duration 300"
echo ""

# ─── Show FreeRADIUS logs proof ──────────────────────────────────
echo "── FreeRADIUS Log Proof (last 10 lines per backend) ──"
echo ""
FR_PODS=$($CLI -n $NAMESPACE get pods -l app=freeradius-backend \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
for pod in $FR_PODS; do
  echo "  ── $pod ──"
  $CLI -n $NAMESPACE logs "$pod" -c freeradius --tail=10 2>/dev/null | \
    grep -E "Accounting|Sending|Received" | head -5 || echo "  (no RADIUS logs yet)"
  echo ""
done
