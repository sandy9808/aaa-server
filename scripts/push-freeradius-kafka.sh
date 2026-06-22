#!/usr/bin/env bash
# Build, verify, and push freeradius-kafka to Docker Hub only.
# Jio virtual-all is pull-through from Docker Hub — push does not work there directly.
set -euo pipefail

TAG="${TAG:-3.2.4-kafka-v2}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

export TAG
"${ROOT}/scripts/build-freeradius-kafka.sh"

DOCKERHUB_IMAGE="docker.io/sandy007x/freeradius-kafka:${TAG}"
JIO_IMAGE="devopsartifact.jio.com/docker-virtual-all/sandy007x/freeradius-kafka:${TAG}"

echo "[*] Pushing ${DOCKERHUB_IMAGE} (Docker Hub only) ..."
docker push "${DOCKERHUB_IMAGE}"

echo "[*] Jio virtual-all mirrors Docker Hub on pull — no direct push."
echo "    Prod image ref: ${JIO_IMAGE}"

echo ""
echo "[*] Verify Docker Hub image ..."
TAG="${TAG}" VERIFY_JIO="${VERIFY_JIO:-1}" "${ROOT}/scripts/verify-freeradius-kafka-image.sh"