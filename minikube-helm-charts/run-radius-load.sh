#!/usr/bin/env bash
exec "$(cd "$(dirname "$0")/.." && pwd)/scripts/run-radius-load.sh" "$@"