#!/usr/bin/env bash
# Build freeradius-kafka for linux/amd64, tag for Docker Hub + Jio Artifactory virtual-all.
set -euo pipefail

TAG="${TAG:-3.2.4-kafka-v2}"
DOCKER_USER="${DOCKER_USER:-sandy007x}"
PLATFORM="${PLATFORM:-linux/amd64}"
# Use docker.io for build if Jio registry TLS fails locally; override: REGISTRY=devopsartifact.jio.com/docker-virtual-all
REGISTRY="${REGISTRY:-docker.io}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

DOCKERHUB_IMAGE="docker.io/${DOCKER_USER}/freeradius-kafka:${TAG}"
JIO_IMAGE="devopsartifact.jio.com/docker-virtual-all/${DOCKER_USER}/freeradius-kafka:${TAG}"

docker build \
  --no-cache \
  --platform "${PLATFORM}" \
  --build-arg REGISTRY="${REGISTRY}" \
  --build-arg IMAGE_TAG="${TAG}" \
  -t "${DOCKERHUB_IMAGE}" \
  -t "${JIO_IMAGE}" \
  "${ROOT}/freeradius"

echo "[*] Image digest: $(docker image inspect "${DOCKERHUB_IMAGE}" --format '{{.Id}}')"

echo "[*] Verifying rlm_kafka loads in ${DOCKERHUB_IMAGE}..."
docker run --rm --platform "${PLATFORM}" "${DOCKERHUB_IMAGE}" sh -c \
  'freeradius -n radiusd -CX 2>&1 | tee /tmp/check.log; grep -qi "Failed loading module rlm_kafka" /tmp/check.log && exit 1; grep -qi "magic number" /tmp/check.log && exit 1; grep -qi "Configuration appears to be OK" /tmp/check.log'

echo "[✓] Built ${DOCKERHUB_IMAGE}"
echo "[✓] Tagged ${JIO_IMAGE}"
echo ""
echo "Push both registries (prod pulls from Jio virtual-all):"
echo "  docker push ${DOCKERHUB_IMAGE}"
echo "  docker push ${JIO_IMAGE}"