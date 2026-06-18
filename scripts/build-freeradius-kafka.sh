#!/usr/bin/env bash
# Build FreeRADIUS image with rlm_kafka module (vendored in freeradius/rlm_kafka/)
set -euo pipefail

IMAGE="${IMAGE:-devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/aaa/freeradius/freeradius-kafka:latest}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

docker build -t "${IMAGE}" "${ROOT}/freeradius"
echo "[✓] Built ${IMAGE}"
echo "    Push to registry, then helm upgrade with freeradius.kafkaImage.repository/tag"