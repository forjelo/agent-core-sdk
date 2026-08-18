#!/usr/bin/env bash
set -euo pipefail
BIN_DIR="${AGENTCORE_BIN_DIR:-$HOME/.local/bin}"
AGENTCORE_HOME="${AGENTCORE_HOME:-$HOME/.agentcore}"
rm -f "$BIN_DIR/agentcore"
printf '✓ launcher removed\n'
printf 'Agent data/profile registry was preserved at %s\n' "$AGENTCORE_HOME"
printf 'Delete that directory manually only if you explicitly want to remove global Agent Core state.\n'
