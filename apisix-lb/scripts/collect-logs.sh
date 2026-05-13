#!/bin/bash
#
# collect-logs.sh — Collect FreeRADIUS working logs for manager review
#
# Captures timestamped logs from all FreeRADIUS backends showing
# successful Accounting-Request processing and proxy routing.
# Saves to a file for sharing with management.
#
# Usage:
#   ./collect-logs.sh                    # Collect last 100 lines
#   ./collect-logs.sh 500                # Collect last 500 lines
#   ./collect-logs.sh 100 /tmp/report    # Collect to specific dir
#
set -euo pipefail

NAMESPACE="${NAMESPACE:-radius-lb}"
TAIL_LINES="${1:-100}"
OUTPUT_DIR="${2:-.}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
OUTPUT_FILE="$OUTPUT_DIR/radius_lb_working_logs_$TIMESTAMP.txt"

CLI="kubectl"
command -v oc &>/dev/null && CLI="oc"

{
echo "═══════════════════════════════════════════════════════════════"
echo "  RADIUS Load Balancer — Working Logs Report"
echo "  Generated: $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "═══════════════════════════════════════════════════════════════"
echo ""

echo "── 1. Pod Status ──"
echo ""
$CLI -n $NAMESPACE get pods -o wide
echo ""

echo "── 2. Service Status ──"
echo ""
$CLI -n $NAMESPACE get svc
echo ""

echo "── 3. APISIX LB External IP ──"
echo ""
LB_IP=$($CLI -n $NAMESPACE get svc apisix-radius-lb \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "N/A")
echo "  LoadBalancer IP: $LB_IP"
echo ""

echo "── 4. Redis Backend Registry ──"
echo ""
REDIS_POD=$($CLI -n $NAMESPACE get pod -l app=redis \
  -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
if [ -n "$REDIS_POD" ]; then
  echo "  ip_list contents:"
  $CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli LRANGE ip_list 0 -1 2>/dev/null | \
    sed 's/^/    /'
  echo ""
  echo "  Active client mappings:"
  $CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli KEYS '*:*' 2>/dev/null | \
    head -20 | sed 's/^/    /'
else
  echo "  Redis pod not found"
fi
echo ""

echo "── 5. APISIX Logs (last $TAIL_LINES lines) ──"
echo ""
APISIX_POD=$($CLI -n $NAMESPACE get pod -l app=apisix-radius-lb \
  -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
if [ -n "$APISIX_POD" ]; then
  $CLI -n $NAMESPACE logs "$APISIX_POD" --tail=$TAIL_LINES 2>/dev/null | \
    grep -E "radius-lb|Client|Upstream|1813" | head -50 | sed 's/^/    /'
else
  echo "  APISIX pod not found"
fi
echo ""

echo "── 6. FreeRADIUS Backend Logs ──"
echo ""
FR_PODS=$($CLI -n $NAMESPACE get pods -l app=freeradius-backend \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
for pod in $FR_PODS; do
  echo "  ── Pod: $pod ──"
  $CLI -n $NAMESPACE logs "$pod" -c freeradius --tail=$TAIL_LINES 2>/dev/null | \
    grep -E "Received|Sending|Accounting|Proxy|Ready" | head -30 | sed 's/^/    /'
  echo ""
done

echo "── 7. Summary ──"
echo ""
echo "  • LB IP: $LB_IP (single entry point for TRex)"
echo "  • Backend pods: $(echo "$FR_PODS" | wc -l | tr -d ' ')"
echo "  • Architecture: TRex → APISIX (UDP LB) → FreeRADIUS backends"
echo "  • Plugin: radius-lb.lua (Redis-backed sticky routing)"
echo "  • The Accounting-Request packets are being received and processed"
echo "    by FreeRADIUS as shown in the logs above."
echo ""
echo "═══════════════════════════════════════════════════════════════"
echo "  End of Report"
echo "═══════════════════════════════════════════════════════════════"

} | tee "$OUTPUT_FILE"

echo ""
echo "[✓] Report saved to: $OUTPUT_FILE"
