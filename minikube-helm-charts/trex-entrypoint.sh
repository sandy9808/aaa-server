#!/bin/bash
# Start TRex STL server (trexcisco/trex) then run radload.py against APISIX stream LB.
set -euo pipefail

RADIUS_TARGET="${RADIUS_TARGET:-apisix-radius-lb.freeradius.svc.cluster.local}"
RADIUS_PPS="${RADIUS_PPS:-50}"
RADIUS_DURATION="${RADIUS_DURATION:-120}"
RADIUS_SECRET="${RADIUS_SECRET:-testing123}"

TREX_BIN="$(find / -maxdepth 4 -name 't-rex-64' -type f 2>/dev/null | head -1 || true)"
if [[ -z "${TREX_BIN}" ]]; then
  echo "[!] t-rex-64 not found in trexcisco/trex image" >&2
  exit 1
fi
TREX_DIR="$(dirname "${TREX_BIN}")"
cd "${TREX_DIR}"

cp /scripts/radload.py ./radload.py
cp /scripts/trex_cfg.minikube.yaml /etc/trex_cfg.yaml

echo "[*] Starting TRex STL server (interactive, low_end) in ${TREX_DIR}..."
./t-rex-64 -i --cfg /etc/trex_cfg.yaml &
TREX_PID=$!

cleanup() {
  kill "${TREX_PID}" 2>/dev/null || true
}
trap cleanup EXIT

echo "[*] Waiting for TRex RPC on :4501..."
for _ in $(seq 1 45); do
  if python3 -c "import socket; s=socket.socket(); s.settimeout(1); s.connect(('127.0.0.1', 4501))" 2>/dev/null; then
    echo "[✓] TRex RPC ready"
    break
  fi
  sleep 1
done

TARGET_IP="$(getent ahostsv4 "${RADIUS_TARGET}" | awk '{print $1; exit}')"
if [[ -z "${TARGET_IP}" ]]; then
  echo "[!] Could not resolve ${RADIUS_TARGET}" >&2
  exit 1
fi

POD_IP="$(hostname -i 2>/dev/null | awk '{print $1}' || true)"
SRC_IP="${POD_IP:-10.0.0.1}"
SRC_MAC="$(cat /sys/class/net/eth0/address 2>/dev/null || echo 02:00:00:00:00:01)"
DST_MAC="02:00:00:00:00:02"

echo "[*] radload.py STL → ${RADIUS_TARGET} (${TARGET_IP}):1813 @ ${RADIUS_PPS} PPS for ${RADIUS_DURATION}s"
python3 ./radload.py \
  --server 127.0.0.1 \
  --target "${TARGET_IP}" \
  --src-ip "${SRC_IP}" \
  --src-mac "${SRC_MAC}" \
  --dst-mac "${DST_MAC}" \
  --ipv4 \
  --no-vlan \
  --secret "${RADIUS_SECRET}" \
  --pps "${RADIUS_PPS}" \
  --duration "${RADIUS_DURATION}"