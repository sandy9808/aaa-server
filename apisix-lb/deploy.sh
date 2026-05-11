#!/bin/bash
#
# deploy.sh — One-click deployment for the APISIX RADIUS Load Balancer
#
# Usage:
#   ./deploy.sh                    # Deploy everything
#   ./deploy.sh apply              # Same as above
#   ./deploy.sh delete             # Tear down everything
#   ./deploy.sh status             # Check deployment status
#
set -euo pipefail

NAMESPACE="radius-lb"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TEMPLATES_DIR="$SCRIPT_DIR/templates"
SCRIPTS_DIR="$SCRIPT_DIR/scripts"

# Auto-detect oc vs kubectl
CLI="kubectl"
if command -v oc &>/dev/null; then
  CLI="oc"
fi

case "${1:-apply}" in
  apply)
    echo "═══════════════════════════════════════════════════════════"
    echo "  Deploying APISIX RADIUS Load Balancer"
    echo "═══════════════════════════════════════════════════════════"

    echo "[1/8] Creating namespace and ServiceAccount..."
    $CLI apply -f "$TEMPLATES_DIR/01-redis.yaml"

    echo "[2/8] Waiting for Redis to be ready..."
    $CLI -n $NAMESPACE rollout status deployment/redis --timeout=120s

    echo "[3/8] Deploying APISIX config..."
    $CLI apply -f "$TEMPLATES_DIR/02-apisix-config.yaml"

    echo "[4/8] Deploying RADIUS LB plugin..."
    $CLI apply -f "$TEMPLATES_DIR/03-radius-lb-plugin.yaml"

    echo "[5/8] Deploying APISIX route..."
    $CLI apply -f "$TEMPLATES_DIR/04-apisix-route.yaml"

    echo "[6/8] Deploying APISIX (hostNetwork) + MetalLB pool..."
    $CLI apply -f "$TEMPLATES_DIR/08-metallb-pool.yaml" 2>/dev/null || echo "  (MetalLB pool may already exist)"
    $CLI apply -f "$TEMPLATES_DIR/05-apisix-deployment.yaml"
    $CLI apply -f "$TEMPLATES_DIR/06-apisix-service.yaml"

    echo "[7/8] Deploying FreeRADIUS backends..."
    $CLI apply -f "$TEMPLATES_DIR/07-freeradius-backend.yaml"

    echo "[8/8] Waiting for FreeRADIUS backends to be ready..."
    $CLI -n $NAMESPACE rollout status deployment/freeradius-backend --timeout=180s

    echo ""
    echo "═══════════════════════════════════════════════════════════"
    echo "  Deployment complete!"
    echo "═══════════════════════════════════════════════════════════"
    echo ""
    echo "Next steps:"
    echo "  1. Register backends:  $SCRIPTS_DIR/register-backends.sh"
    echo "  2. Prewarm LB:         $SCRIPTS_DIR/prewarm-lb.sh"
    echo "  3. Get LB IP:          $CLI -n $NAMESPACE get svc apisix-radius-lb"
    echo ""
    ;;

  delete)
    echo "Tearing down APISIX RADIUS LB..."
    $CLI delete -f "$TEMPLATES_DIR/" --ignore-not-found -n $NAMESPACE
    $CLI delete namespace $NAMESPACE --ignore-not-found
    echo "Done."
    ;;

  status)
    echo "═══ Namespace: $NAMESPACE ═══"
    echo ""
    echo "── Pods ──"
    $CLI -n $NAMESPACE get pods -o wide
    echo ""
    echo "── Services ──"
    $CLI -n $NAMESPACE get svc
    echo ""
    echo "── LB External IP ──"
    $CLI -n $NAMESPACE get svc apisix-radius-lb -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null
    echo ""
    echo ""
    echo "── Redis ip_list ──"
    REDIS_POD=$($CLI -n $NAMESPACE get pod -l app=redis -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
    if [ -n "$REDIS_POD" ]; then
      $CLI -n $NAMESPACE exec "$REDIS_POD" -- redis-cli LRANGE ip_list 0 -1
    else
      echo "  Redis pod not found"
    fi
    ;;

  *)
    echo "Usage: $0 {apply|delete|status}"
    exit 1
    ;;
esac
