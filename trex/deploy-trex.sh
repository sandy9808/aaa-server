#!/bin/bash
# ══════════════════════════════════════════════════════════════
# TRex RADIUS Load Generator - Deploy Script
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
# ══════════════════════════════════════════════════════════════

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="${SCRIPT_DIR}/k8s"
NS="trex-system"
ACTION="${1:-status}"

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
    node_arch=$(kubectl get nodes -o jsonpath='{.items[0].status.nodeInfo.architecture}' 2>/dev/null || echo "unknown")
    if [ "${node_arch}" != "amd64" ]; then
        warn "Node architecture is '${node_arch}' — TRex image is amd64 only!"
        warn "The TRex pod will fail to start on this cluster."
        warn "Use these YAMLs on your amd64 production cluster instead."
        return 1
    fi
    return 0
}

apply_base() {
    log "Creating namespace and ConfigMaps..."
    kubectl apply -f "${K8S_DIR}/00-trex-namespace.yaml"
    kubectl apply -f "${K8S_DIR}/01-trex-config.yaml"
    kubectl apply -f "${K8S_DIR}/02-trex-scripts.yaml"
    kubectl apply -f "${K8S_DIR}/03-trex-entrypoint.yaml"
    log "Base resources applied."
}

case "${ACTION}" in
    apply)
        log "Deploying TRex RADIUS Generator (Deployment mode)..."
        check_arch || warn "Proceeding anyway — deployment will be created but pod may not schedule."
        apply_base
        kubectl apply -f "${K8S_DIR}/04-trex-deployment.yaml"
        log "Deployment created. Check status: kubectl -n ${NS} get pods"
        ;;

    job)
        log "Launching one-shot TRex load test Job..."
        check_arch || warn "Proceeding anyway."
        apply_base
        # Delete previous job if exists
        kubectl delete job trex-radius-test -n "${NS}" --ignore-not-found=true
        kubectl apply -f "${K8S_DIR}/05-trex-job.yaml"
        log "Job created. Monitor: kubectl -n ${NS} logs -f job/trex-radius-test"
        ;;

    interactive)
        log "Launching interactive TRex pod..."
        check_arch || warn "Proceeding anyway."
        apply_base
        kubectl delete pod trex-interactive -n "${NS}" --ignore-not-found=true
        kubectl apply -f "${K8S_DIR}/06-trex-interactive.yaml"
        log "Interactive pod created."
        log "Attach: kubectl -n ${NS} exec -it trex-interactive -- bash"
        ;;

    delete)
        log "Removing all TRex resources..."
        kubectl delete -f "${K8S_DIR}/" --ignore-not-found=true
        log "All TRex resources removed."
        ;;

    status)
        echo ""
        log "TRex System Status:"
        echo "─────────────────────────────────────────"
        kubectl get all -n "${NS}" 2>/dev/null || warn "Namespace ${NS} not found."
        echo ""
        kubectl get configmaps -n "${NS}" 2>/dev/null || true
        echo "─────────────────────────────────────────"
        ;;

    *)
        err "Unknown action: ${ACTION}"
        echo "Usage: $0 [apply|delete|job|interactive|status]"
        exit 1
        ;;
esac
