#!/usr/bin/env bash
# Build warehouse-writer for amd64; tag Docker Hub + Jio virtual-all.
set -euo pipefail

TAG="${TAG:-1.0.0-amd64}"
DOCKER_USER="${DOCKER_USER:-sandy007x}"
PLATFORM="${PLATFORM:-linux/amd64}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

DOCKERHUB_IMAGE="docker.io/${DOCKER_USER}/warehouse-writer:${TAG}"
JIO_IMAGE="devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/warehouse-writer:${TAG}"

echo "[*] Building ${PLATFORM} warehouse-writer image..."
docker build \
  --platform "${PLATFORM}" \
  -f "${ROOT}/warehouse-writer.Dockerfile" \
  -t "${DOCKERHUB_IMAGE}" \
  -t "${JIO_IMAGE}" \
  "${ROOT}"

echo "[✓] Built ${DOCKERHUB_IMAGE}"
echo "[✓] Tagged ${JIO_IMAGE}"
echo ""
echo "Push to Docker Hub (Jio virtual-all pulls through from here):"
echo "  docker push ${DOCKERHUB_IMAGE}"
