#!/bin/bash
#
# register-backends.sh — Register FreeRADIUS pod IPs in Redis ip_list
#
# This script discovers all running FreeRADIUS backend pod IPs
# and pushes them into the Redis ip_list for the APISIX radius-lb
# plugin to use as upstream targets.
#
# Usage:
#   ./register-backends.sh                    # Auto-discover from K8s
#   ./register-backends.sh manual IP1 IP2...  # Register specific IPs
#
set -euo pipefail

CLI="kubectl"
command -v oc &>/dev/null && CLI="oc"

if [ -z "${NAMESPACE:-}" ]; then
  NAMESPACE=$($CLI config view --minify -o jsonpath='{..namespace}' 2>/dev/null)
  if [ -z "$NAMESPACE" ]; then
    NAMESPACE="default"
  fi
fi

BACKEND_APP="${BACKEND_APP:-radius-proxy}"
REDIS_SVC="redis.${NAMESPACE}.svc.cluster.local"
REDIS_PORT=6379

echo "═══════════════════════════════════════════════════════════"
echo "  Registering FreeRADIUS Backends in Redis"
echo "═══════════════════════════════════════════════════════════"
echo "  Namespace: $NAMESPACE   BACKEND_APP: $BACKEND_APP"

# Get Redis pod for exec
REDIS_POD=$($CLI -n $NAMESPACE get pod -l app=redis -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | head -n 1)
if [ -z "$REDIS_POD" ]; then
  echo "[✗] Redis pod not found in namespace $NAMESPACE"
  exit 1
fi
echo "[✓] Redis pod: $REDIS_POD"

# Flush old ip_list
echo "[*] Flushing old ip_list..."
$CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli -h ::1 DEL ip_list

if [ "${1:-}" = "manual" ]; then
  # Manual mode: user provides IPs
  shift
  BACKEND_IPS=("$@")
  echo "[*] Manual mode: ${#BACKEND_IPS[@]} IPs provided"
else
  # Auto-discover from K8s: get all ready FreeRADIUS backend pod IPs
  echo "[*] Auto-discovering FreeRADIUS backend pod IPs..."
  BACKEND_IPS=()
  while IFS= read -r ip; do
    if [ -n "$ip" ]; then
      BACKEND_IPS+=("$ip")
    fi
  done < <($CLI -n $NAMESPACE get pods -l app="$BACKEND_APP" \
    -o jsonpath='{range .items[?(@.status.phase=="Running")]}{.status.podIP}{"\n"}{end}')
fi

if [ ${#BACKEND_IPS[@]} -eq 0 ]; then
  echo "[✗] No backend IPs found!"
  echo "    Check: $CLI -n $NAMESPACE get pods -l app=$BACKEND_APP"
  exit 1
fi

echo "[*] Registering ${#BACKEND_IPS[@]} backends:"
for ip in "${BACKEND_IPS[@]}"; do
  echo "    → $ip"
  $CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli -h ::1 RPUSH ip_list "$ip"
done

echo ""
echo "[✓] Verification:"
$CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli -h ::1 LRANGE ip_list 0 -1
echo ""
echo "[✓] Done! ${#BACKEND_IPS[@]} backends registered."
echo ""
echo "Next: Run prewarm-lb.sh to warm up the load balancer"
