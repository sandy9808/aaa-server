#!/usr/bin/env bash
# Build radius-load (radclient + PCAP txt) for amd64; tag Docker Hub + Jio virtual-all.
set -euo pipefail

TAG="${TAG:-1.0.0}"
DOCKER_USER="${DOCKER_USER:-sandy007x}"
PLATFORM="${PLATFORM:-linux/amd64}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

DOCKERHUB_IMAGE="docker.io/${DOCKER_USER}/radius-load:${TAG}"
JIO_IMAGE="devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/radius-load:${TAG}"

docker build \
  --platform "${PLATFORM}" \
  -t "${DOCKERHUB_IMAGE}" \
  -t "${JIO_IMAGE}" \
  "${ROOT}/load-generator"

echo "[✓] Built ${DOCKERHUB_IMAGE}"
echo "[✓] Tagged ${JIO_IMAGE}"
echo ""
echo "Push:"
echo "  docker push ${DOCKERHUB_IMAGE}"
echo "  docker push ${JIO_IMAGE}"