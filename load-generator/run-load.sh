#!/bin/sh
# Replay PCAP-derived radclient attribute lines to APISIX RADIUS LB.
set -eu

# Helm sets RADIUS_TARGET to apisix-radius-lb.<namespace>.svc.cluster.local.
# Fallback: short name (works when exec'd from radius-load in the same namespace).
RADIUS_TARGET="${RADIUS_TARGET:-apisix-radius-lb}"
RADIUS_SECRET="${RADIUS_SECRET:-testing123}"
PPS="${PPS:-10}"
REPEAT="${REPEAT:-1}"

# If ACCT_FILE is explicitly set and exists, use only that one.
# Otherwise, run ALL *.radclient.txt files present in the image.
if [ -n "${ACCT_FILE:-}" ] && [ -f "${ACCT_FILE}" ]; then
  FILES_LIST="$ACCT_FILE"
else
  FILES_LIST=$(ls /opt/radius-load/*.radclient.txt 2>/dev/null || true)
fi

if [ -z "$FILES_LIST" ]; then
  echo "[!] No radclient txt files found in /opt/radius-load/" >&2
  exit 1
fi

if [ "${PPS}" -gt 0 ] 2>/dev/null; then
  INTERVAL=$(awk -v pps="${PPS}" 'BEGIN { printf "%.6f", 1 / pps }')
else
  INTERVAL=0
fi

echo "[*] radius-load → ${RADIUS_TARGET}:1813"
echo "[*] files: $FILES_LIST  repeat=${REPEAT} pps=${PPS}"

sent=0
fail=0

# Split on newlines/spaces (filenames have no spaces)
for ACCT_FILE in $FILES_LIST; do
  if [ ! -f "${ACCT_FILE}" ]; then
    continue
  fi

  LINE_COUNT=$(grep -cve '^[[:space:]]*$' "${ACCT_FILE}" || true)
  if [ "${LINE_COUNT}" -eq 0 ]; then
    echo "[!] No accounting lines in ${ACCT_FILE}" >&2
    continue
  fi

  echo "[*] Processing file=${ACCT_FILE} lines=${LINE_COUNT}"

  rep=1
  while [ "${rep}" -le "${REPEAT}" ]; do
    while IFS= read -r line || [ -n "${line}" ]; do
      case "${line}" in
        "" | \#*) continue ;;
      esac
      sent=$((sent + 1))
      if printf '%s\n' "${line}" | radclient "${RADIUS_TARGET}:1813" acct "${RADIUS_SECRET}" >/dev/null 2>&1; then
        fname=${ACCT_FILE##*/}
        echo "[✓] #${sent} rep=${rep}/${REPEAT} file=$fname $(echo "${line}" | cut -d, -f1-3)"
      else
        fail=$((fail + 1))
        echo "[!] #${sent} radclient failed: ${line}" >&2
      fi
      if [ "${INTERVAL}" != "0" ]; then
        sleep "${INTERVAL}"
      fi
    done < "${ACCT_FILE}"
    rep=$((rep + 1))
  done
done

echo "[✓] Done: sent=${sent} failed=${fail}"
[ "${fail}" -eq 0 ]