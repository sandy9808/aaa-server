#!/usr/bin/env bash
# Build and load images into minikube for local testing.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="${TAG:-3.2.4-kafka-arm64-native}"

echo "[*] Building arm64 freeradius-kafka (minikube / Apple Silicon)..."
docker build --platform linux/arm64 \
  -f "${ROOT}/freeradius/Dockerfile.arm64" \
  --build-arg REGISTRY=docker.io \
  -t "sandy007x/freeradius-kafka:${TAG}" \
  "${ROOT}/freeradius"

echo "[*] Pulling dependency images..."
docker pull bitnamilegacy/kafka:3.9.0
docker pull apache/apisix:3.11.0-debian
docker pull freeradius/freeradius-server:latest

echo "[*] Loading into minikube..."
minikube image load "sandy007x/freeradius-kafka:${TAG}"
minikube image load bitnamilegacy/kafka:3.9.0
minikube image load apache/apisix:3.11.0-debian
minikube image load freeradius/freeradius-server:latest

echo "[✓] Images ready in minikube"