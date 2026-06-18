#!/usr/bin/env bash
# Copy the single-file TRex RADIUS load test to a TRex host.
set -euo pipefail

TREX_DIR="${TREX_DIR:-/opt/trex/v3.06}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${REPO_ROOT}/trex/radload.py"

if [[ ! -f "${SRC}" ]]; then
  echo "[!] Missing ${SRC}" >&2
  exit 1
fi

mkdir -p "${TREX_DIR}"
cp "${SRC}" "${TREX_DIR}/radload.py"
chmod +x "${TREX_DIR}/radload.py"

echo "[✓] Installed ${TREX_DIR}/radload.py"
echo
echo "Step 1 — Start TRex server:"
echo "  /opt/trex/v3.06/t-rex-64 -i -c 4 --cfg /etc/trex_cfg_radius.yaml"
echo
echo "Step 2 — Run load test:"
echo "  cd ${TREX_DIR} && python3 radload.py --pps 500 --duration 300"