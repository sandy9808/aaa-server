#!/usr/bin/env bash
# Diagnose freeradius-kafka image: local, Docker Hub, and (optional) Jio registry.
set -euo pipefail

TAG="${TAG:-3.2.4-kafka-v2}"
DOCKER_USER="${DOCKER_USER:-sandy007x}"
PLATFORM="${PLATFORM:-linux/amd64}"

DOCKERHUB="docker.io/${DOCKER_USER}/freeradius-kafka:${TAG}"
JIO="devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/freeradius-kafka:${TAG}"

check_image() {
  local ref="$1"
  local label="$2"
  echo ""
  echo "========== ${label} =========="
  echo "Image: ${ref}"

  if ! docker pull --platform "${PLATFORM}" "${ref}" 2>&1; then
    echo "[FAIL] pull failed for ${ref}"
    return 1
  fi

  local digest
  digest="$(docker image inspect "${ref}" --format '{{.Id}}')"
  echo "[OK] digest: ${digest}"

  docker run --rm --platform "${PLATFORM}" --entrypoint sh "${ref}" -c '
    set -e
    echo "--- freeradius version ---"
    freeradius -v 2>&1 | head -2
    echo "--- rlm_kafka.so ---"
    ls -la /usr/lib/freeradius/rlm_kafka.so
    file /usr/lib/freeradius/rlm_kafka.so 2>/dev/null || true
    echo "--- config check ---"
    freeradius -n radiusd -CX 2>&1 | tee /tmp/fr.log
    if grep -qi "magic number" /tmp/fr.log; then
      echo "[FAIL] magic number mismatch"
      exit 2
    fi
    if grep -qi "Failed loading module rlm_kafka" /tmp/fr.log; then
      echo "[FAIL] rlm_kafka failed to load"
      exit 3
    fi
    if ! grep -qi "Loaded module rlm_kafka" /tmp/fr.log; then
      echo "[FAIL] rlm_kafka not loaded"
      exit 4
    fi
    if ! grep -qi "Configuration appears to be OK" /tmp/fr.log; then
      echo "[FAIL] config check failed"
      exit 5
    fi
    echo "[OK] rlm_kafka loads; config OK"
  '
}

echo "Prod helm values pull from Jio, NOT Docker Hub unless you changed values.yaml:"
echo "  devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/freeradius-kafka:${TAG}"
echo ""

FAILED=0
check_image "${DOCKERHUB}" "Docker Hub (push target)" || FAILED=1

if [[ "${VERIFY_JIO:-1}" == "1" ]]; then
  if check_image "${JIO}" "Jio virtual-all (prod pull-through)"; then
    echo "[OK] Jio pull-through has the new tag"
  else
    echo "[WARN] Jio pull-through not ready yet — prod may need a few minutes after Docker Hub push"
    echo "       Helm values use: ${JIO}"
  fi
fi

if [[ "${FAILED}" -ne 0 ]]; then
  echo ""
  echo "[!] Docker Hub image failed verification. Fix build before deploying."
  exit 1
fi

echo ""
echo "[✓] Docker Hub image verified. Prod pulls via Jio virtual-all using tag: ${TAG}"