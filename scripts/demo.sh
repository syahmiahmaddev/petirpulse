#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "=== PetirPulse Demo Setup (7-step PRD sequence) ==="
./scripts/reset.sh

echo ""
echo "Demo pages once services are running:"
echo "  Dashboard:  http://localhost:3000/dashboard"
echo "  5G & Edge:  http://localhost:3000/network"
echo "  Phone:      http://localhost:3000/phone"
echo "  Ledger:     http://localhost:3000/ledger"
echo "  Demo panel: http://localhost:3000/demo"
echo ""
echo "Starting all four services..."
exec ./scripts/dev.sh
