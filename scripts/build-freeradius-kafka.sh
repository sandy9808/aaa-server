#!/usr/bin/env bash
# Build freeradius-kafka for linux/amd64, tag for Docker Hub + Jio Artifactory virtual-all.
set -euo pipefail

TAG="${TAG:-3.2.4-kafka}"
DOCKER_USER="${DOCKER_USER:-sandy007x}"
PLATFORM="${PLATFORM:-linux/amd64}"
# Use docker.io for build if Jio registry TLS fails locally; override: REGISTRY=devopsartifact.jio.com/docker-virtual-all
REGISTRY="${REGISTRY:-docker.io}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

DOCKERHUB_IMAGE="docker.io/${DOCKER_USER}/freeradius-kafka:${TAG}"
JIO_IMAGE="devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/freeradius-kafka:${TAG}"

docker build \
  --platform "${PLATFORM}" \
  --build-arg REGISTRY="${REGISTRY}" \
  --build-arg IMAGE_TAG="${TAG}" \
  -t "${DOCKERHUB_IMAGE}" \
  -t "${JIO_IMAGE}" \
  "${ROOT}/freeradius"

echo "[✓] Built ${DOCKERHUB_IMAGE}"
echo "[✓] Tagged ${JIO_IMAGE}"
echo ""
echo "Push to Docker Hub:"
echo "  docker push ${DOCKERHUB_IMAGE}"