#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENTCORE_HOME="${AGENTCORE_HOME:-$HOME/.agentcore}"
RUNTIME_DIR="$AGENTCORE_HOME/runtime"
VENV_DIR="$RUNTIME_DIR/venv"
BIN_DIR="${AGENTCORE_BIN_DIR:-$HOME/.local/bin}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

printf 'Agent Core installer\n'
printf '  source: %s\n' "$SOURCE_DIR"
printf '  home:   %s\n' "$AGENTCORE_HOME"

"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Agent Core requires Python 3.11+")
print(f"  python: {sys.version.split()[0]}")
PY

mkdir -p "$RUNTIME_DIR" "$BIN_DIR"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV_DIR/bin/python" -m pip install "$SOURCE_DIR[browser,mcp,ui]"

ln -sf "$VENV_DIR/bin/agentcore" "$BIN_DIR/agentcore"

if [ "${AGENTCORE_SKIP_BROWSER:-0}" != "1" ]; then
  "$VENV_DIR/bin/python" -m playwright install chromium || {
    printf '\n! Chromium install failed. You can retry with:\n  %s -m playwright install chromium\n' "$VENV_DIR/bin/python"
  }
fi

printf '\n✓ Agent Core installed\n'
printf '  command: %s/agentcore\n' "$BIN_DIR"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  printf '\nAdd this to your shell profile if `agentcore` is not found:\n'
  printf '  export PATH="%s:$PATH"\n' "$BIN_DIR"
fi
printf '\nNext:\n  agentcore setup\n  agentcore\n'
