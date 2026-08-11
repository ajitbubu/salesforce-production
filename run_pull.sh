#!/bin/bash
# Runner for pull_consents.py — designed for manual use or cron.
#
# Usage:
#   ./run_pull.sh                      # pull ALL consents
#   ./run_pull.sh alice@example.com    # pull one person's consents
#
# Output lands in exports/, log output in logs/pull.log (both inside this folder).
# Override the org alias with SF_ORG_ALIAS.
# Requires: sf CLI logged in (sf org login web --alias MyOrg) and
#           pip install -r requirements.txt (or a venv — see PY below).
set -u
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

PRODUCTION_DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$PRODUCTION_DIR/logs/pull.log"
ORG="${SF_ORG_ALIAS:-MyOrg}"

# Use a local venv if present, else fall back to system python3
if [ -x "$PRODUCTION_DIR/.venv/bin/python" ]; then
    PY="$PRODUCTION_DIR/.venv/bin/python"
elif [ -x "$PRODUCTION_DIR/../.venv/bin/python" ]; then
    PY="$PRODUCTION_DIR/../.venv/bin/python"
else
    PY="python3"
fi

mkdir -p "$PRODUCTION_DIR/logs" "$PRODUCTION_DIR/exports"

# Cheap query first: forces the sf CLI to refresh the org session if expired
sf data query --query "SELECT Id FROM Organization LIMIT 1" --target-org "$ORG" > /dev/null 2>&1

if "$PY" "$PRODUCTION_DIR/pull_consents.py" ${1:+"$1"} --org "$ORG" >> "$LOG" 2>&1; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✓ Pull completed" >> "$LOG"
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✗ Pull FAILED (see log above)" >> "$LOG"
    exit 1
fi
