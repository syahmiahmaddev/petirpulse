# PetirPulse

**AINXT Enterprise AI Hackathon — Challenge 04: Resilient Infrastructure and Equipment** (Team AINXT 09)

PetirPulse is a predictive maintenance dashboard for building plant rooms that catches two kinds of hidden damage before failure: **slow wear** (`ChillerSense`) and **cumulative lightning-surge exposure** (`SurgeDose`). `SensorDoctor` validates sensor health before blaming any machine, and every suspected fault goes through **SIDANG MESIN** (a four-agent LLM trial: Prosecutor, Defence, Sensor Witness, Judge) followed by deterministic disposition rules.

## Architecture (Four Separate Processes)

```mermaid
flowchart LR
  SIM["Simulator (:8002)<br/>Synthetic readings, strikes, faults"] --> EDGE["Edge Service (:8001)<br/>SensorDoctor, ChillerSense, SurgeDose<br/>(No LLM)"]
  EDGE --> CORE["Core API (:8000)<br/>FastAPI, SQLite, Ranking, SIDANG MESIN"]
  CORE --> UI["Frontend (:3000)<br/>Next.js Dashboard & /phone"]
```

## Quick Start

1. Copy environment template:
   ```bash
   cp .env.example .env
   ```
2. Install Python dependencies (Python 3.11+):
   ```bash
   cd backend && uv venv && source .venv/bin/activate && uv pip install -e ".[dev]"
   ```
3. Install Frontend dependencies (Node.js LTS):
   ```bash
   cd frontend && npm install
   ```
4. Start all four services:
   ```bash
   ./scripts/dev.sh
   ```
5. Reset databases:
   ```bash
   ./scripts/reset.sh
   ```
6. Run tests:
   ```bash
   pytest backend/tests
   ```

## Mandatory Rules

Read [AI_CODING_RULES.md](./AI_CODING_RULES.md) in full before writing or changing any code. Reference documents live in `docs/`.

## What Is Real vs. What Is Simulated

- **Real:** Technician phone on 5G SIM/hotspot (`/phone`), running four-process software, live 4-agent LLM trial.
- **Simulated:** All sensor readings, lightning strikes, sensor nodes, 5G network slice/lanes, edge location, and all kWh / CO2e / cost estimates.
