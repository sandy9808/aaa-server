#!/usr/bin/env bash
# Build and load minikube images (aaa-server + radius-load).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="${TAG:-3.2.4-kafka-arm64-native}"
LOAD_TAG="${LOAD_TAG:-minikube}"

echo "[*] Building arm64 freeradius-kafka (aaa-server image)..."
docker build --platform linux/arm64 \
  -f "${ROOT}/freeradius/Dockerfile.arm64" \
  --build-arg REGISTRY=docker.io \
  -t "sandy007x/freeradius-kafka:${TAG}" \
  "${ROOT}/freeradius"

echo "[*] Building radius-load:${LOAD_TAG} (radclient + PCAP txt)..."
docker build --platform linux/arm64 \
  -f "${ROOT}/load-generator/Dockerfile" \
  -t "sandy007x/radius-load:${LOAD_TAG}" \
  "${ROOT}/load-generator"

echo "[*] Pulling dependency images..."
docker pull bitnamilegacy/kafka:3.9.0
docker pull devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11

echo "[*] Loading into minikube..."
minikube image load "sandy007x/freeradius-kafka:${TAG}"
minikube image load "sandy007x/radius-load:${LOAD_TAG}"
minikube image load bitnamilegacy/kafka:3.9.0
minikube image load devopsartifact.jio.com/ind-indradhanus_app__dev__dcr/iperf_edge/apisix:3.11

echo "[✓] Images ready in minikube"