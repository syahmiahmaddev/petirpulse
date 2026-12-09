#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# The venv's interpreter lives in bin/ on macOS and Linux, Scripts/ on Windows.
PYTHON_BIN="${ROOT_DIR}/backend/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="${ROOT_DIR}/backend/.venv/Scripts/python.exe"
fi
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi

export PYTHONPATH="$ROOT_DIR"

PIDS=()
cleanup() {
  echo "Stopping PetirPulse services..."
  for pid in "${PIDS[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

echo "Starting Simulator on :8002..."
"$PYTHON_BIN" -m uvicorn backend.sim.main:app --host 0.0.0.0 --port 8002 &
PIDS+=($!)

echo "Starting Edge service on :8001..."
"$PYTHON_BIN" -m uvicorn backend.edge.main:app --host 0.0.0.0 --port 8001 &
PIDS+=($!)

echo "Starting Core API on :8000..."
"$PYTHON_BIN" -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 &
PIDS+=($!)

echo "Starting Frontend on :3000..."
(cd "$ROOT_DIR/frontend" && npm run dev) &
PIDS+=($!)

echo "All four PetirPulse services started. Press Ctrl+C to stop."
wait
