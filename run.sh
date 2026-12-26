#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PY="python3"
if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
fi

if command -v open >/dev/null 2>&1; then
  (sleep 1 && open "http://127.0.0.1:8765") >/dev/null 2>&1 &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 1 && xdg-open "http://127.0.0.1:8765") >/dev/null 2>&1 &
fi

exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8765
