#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${ROOT_DIR}/backend/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi

export PYTHONPATH="$ROOT_DIR"

rm -f "$ROOT_DIR/data/petirpulse.db" "$ROOT_DIR/data/ground_truth.db"
mkdir -p "$ROOT_DIR/data"

"$PYTHON_BIN" -c "from backend.app.db import init_db; init_db()"
"$PYTHON_BIN" -c "from backend.sim.ground_truth import init_ground_truth_db; init_ground_truth_db()"

echo "Reset complete: recreated data/petirpulse.db and data/ground_truth.db."
