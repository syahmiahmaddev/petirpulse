#!/usr/bin/env bash
set -euo pipefail

# Starts PetirPulse's three Python backend processes (TR-ARC-01):
#   - Core API on 0.0.0.0:${PORT:-8000} (public Railway entrypoint)
#   - Simulator on 127.0.0.1:8002
#   - Edge service on 127.0.0.1:8001 (separate OS process, never calls LLM)

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export PYTHONPATH="$ROOT_DIR"
CORE_PORT="${PORT:-8000}"

# Always bind internal loopback URLs to the container's active ports so stale
# localhost:8000 env vars can never break Edge -> Core delivery on Railway.
export CORE_API_URL="http://127.0.0.1:${CORE_PORT}"
export EDGE_URL="http://127.0.0.1:8001"
export SIM_URL="http://127.0.0.1:8002"
export DEMO_MODE="${DEMO_MODE:-true}"

mkdir -p "$ROOT_DIR/data"

PIDS=()
cleanup() {
  echo "Stopping PetirPulse backend processes..."
  for pid in "${PIDS[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

echo "Starting Simulator on 127.0.0.1:8002..."
python3 -m uvicorn backend.sim.main:app --host 127.0.0.1 --port 8002 &
PIDS+=($!)

echo "Starting Core API on 0.0.0.0:${CORE_PORT}..."
python3 -m uvicorn backend.app.main:app --host 0.0.0.0 --port "${CORE_PORT}" &
CORE_PID=$!
PIDS+=("$CORE_PID")

# Wait briefly so Simulator and Core API are listening before Edge connects
sleep 2

echo "Starting Edge service on 127.0.0.1:8001 (CORE_API_URL=${CORE_API_URL})..."
python3 -m uvicorn backend.edge.main:app --host 127.0.0.1 --port 8001 &
PIDS+=($!)

wait "$CORE_PID"
