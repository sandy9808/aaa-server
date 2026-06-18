#!/usr/bin/env bash
# Install TRex RADIUS load-test scripts onto a TRex host.
set -euo pipefail

TREX_DIR="${TREX_DIR:-/opt/trex/v3.06}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TREX_SRC="${REPO_ROOT}/trex"

required=(
  radload.py
  trex_radius_runner.py
  radius_packet_profile.py
  pcap_profile.json
)

echo "Installing TRex RADIUS load test files to ${TREX_DIR}"
for f in "${required[@]}"; do
  if [[ ! -f "${TREX_SRC}/${f}" ]]; then
    echo "[!] Missing ${TREX_SRC}/${f}" >&2
    exit 1
  fi
done

mkdir -p "${TREX_DIR}"
cp "${required[@]/#/${TREX_SRC}/}" "${TREX_DIR}/"
chmod +x "${TREX_DIR}/radload.py" "${TREX_DIR}/trex_radius_runner.py"

echo "[✓] Installed:"
ls -1 "${TREX_DIR}"/{radload.py,trex_radius_runner.py,radius_packet_profile.py,pcap_profile.json}
echo
echo "Run:"
echo "  cd ${TREX_DIR} && python3 radload.py --profile-file pcap_profile.json --pps 500"