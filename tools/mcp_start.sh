#!/usr/bin/env bash
set -euo pipefail

cd /opt/quant-sosofl

PY="./.venv/bin/python"
if [ ! -x "$PY" ]; then
  PY="python3"
fi

export MCP_ALLOW_PATHS="${MCP_ALLOW_PATHS:-/var/lib/quant-sosofl/phase_e_current}"

exec "$PY" -u tools/mcp_server.py
