#!/bin/bash
# ══════════════════════════════════════════════════════════════
# TRex RADIUS Load Generator — Deploy Script (OpenShift / K8s)
# ══════════════════════════════════════════════════════════════
# Usage:
#   ./deploy-trex.sh [apply|delete|job|interactive|status]
#
# Modes:
#   apply       - Deploy TRex as a Deployment (long-running)
#   delete      - Remove all TRex resources
#   job         - Run a one-shot load test Job
#   interactive - Launch interactive pod for manual testing
#   status      - Show current TRex pod status
#
# Works with both `oc` (OpenShift) and `kubectl` (vanilla K8s).
# ══════════════════════════════════════════════════════════════

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="${SCRIPT_DIR}/k8s"
NS="trex-system"
ACTION="${1:-status}"

# Auto-detect CLI: prefer oc, fallback to kubectl
if command -v oc &>/dev/null; then
    CLI="oc"
elif command -v kubectl &>/dev/null; then
    CLI="kubectl"
else
    echo "[✗] Neither 'oc' nor 'kubectl' found in PATH."
    exit 1
fi

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log()  { echo -e "${GREEN}[+]${NC} $1"; }
warn() { echo -e "${YELLOW}[!]${NC} $1"; }
err()  { echo -e "${RED}[✗]${NC} $1"; }

check_arch() {
    local node_arch
    node_arch=$($CLI get nodes -o jsonpath='{.items[0].status.nodeInfo.architecture}' 2>/dev/null || echo "unknown")
    if [ "${node_arch}" != "amd64" ]; then
        warn "Node architecture is '${node_arch}' — TRex image is amd64 only!"
        warn "The TRex pod will fail to schedule on this cluster."
        warn "Use these YAMLs on your amd64 production cluster instead."
        return 1
    fi
    return 0
}

apply_base() {
    log "Using CLI: ${CLI}"
    log "Creating namespace, RBAC/SCC, and ConfigMaps..."
    $CLI apply -f "${K8S_DIR}/00-trex-namespace.yaml"
    $CLI apply -f "${K8S_DIR}/02-trex-rbac-scc.yaml"
    $CLI apply -f "${K8S_DIR}/01-trex-config.yaml"
    $CLI apply -f "${K8S_DIR}/03-trex-scripts.yaml"
    $CLI apply -f "${K8S_DIR}/04-trex-entrypoint.yaml"
    log "Base resources applied (namespace + SA + SCC + ConfigMaps)."
}

case "${ACTION}" in
    apply)
        log "Deploying TRex RADIUS Generator (Deployment mode)..."
        check_arch || warn "Proceeding anyway — deployment will be created but pod may not schedule."
        apply_base
        $CLI apply -f "${K8S_DIR}/05-trex-deployment.yaml"
        log "Deployment created. Check status:"
        log "  ${CLI} -n ${NS} get pods"
        log "  ${CLI} -n ${NS} logs -f deployment/trex-radius-generator"
        ;;

    job)
        log "Launching one-shot TRex load test Job..."
        check_arch || warn "Proceeding anyway."
        apply_base
        $CLI delete job trex-radius-test -n "${NS}" --ignore-not-found=true
        $CLI apply -f "${K8S_DIR}/06-trex-job.yaml"
        log "Job created. Monitor:"
        log "  ${CLI} -n ${NS} logs -f job/trex-radius-test"
        ;;

    interactive)
        log "Launching interactive TRex pod..."
        check_arch || warn "Proceeding anyway."
        apply_base
        $CLI delete pod trex-interactive -n "${NS}" --ignore-not-found=true
        $CLI apply -f "${K8S_DIR}/07-trex-interactive.yaml"
        log "Interactive pod created. Attach:"
        log "  ${CLI} -n ${NS} exec -it trex-interactive -- bash"
        ;;

    delete)
        log "Removing all TRex resources..."
        $CLI delete -f "${K8S_DIR}/" --ignore-not-found=true
        log "All TRex resources removed."
        ;;

    status)
        echo ""
        log "TRex System Status (${CLI}):"
        echo "─────────────────────────────────────────"
        $CLI get all -n "${NS}" 2>/dev/null || warn "Namespace ${NS} not found."
        echo ""
        $CLI get configmaps -n "${NS}" 2>/dev/null || true
        echo ""
        $CLI get sa -n "${NS}" 2>/dev/null || true
        echo "─────────────────────────────────────────"
        ;;

    *)
        err "Unknown action: ${ACTION}"
        echo "Usage: $0 [apply|delete|job|interactive|status]"
        exit 1
        ;;
esac
