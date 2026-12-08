# PetirPulse — Architecture & Document Decisions Log

> Precedence when documents conflict: **SRS → TDD → TRD → PRD** (see `AI_CODING_RULES.md` §1).

## Open Items Tracked in `config/config.yaml`

| ID | Area | Status | Notes |
| --- | --- | --- | --- |
| OPEN-01 | `llm.provider` / `LLM_MODEL` | Open (SRS open item 3) | Configured via env vars (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`). Use `mock` for unit tests and offline dev. |
| OPEN-02 | `assets.*.spd` mapping | Open (SRS open item 5) | Default prototype maps `CH-1`, `PU-1`, `PU-2`, `SB-1` to `SPD-1`. |
| OPEN-03 | `ledger.grid_emission_factor_kg_per_kwh` | Open | Set to `null` by default; UI displays `"emission factor not configured"` until a cited source & year are configured. |

## Prompt 0 Kickoff Decisions

- **D-001 (SQLite database paths):** Operational DB stored at `data/petirpulse.db` and ground-truth DB isolated at `data/ground_truth.db`. Only `backend/sim/ground_truth.py`, `scripts/build_cached_verdicts.py`, and `scripts/evaluate_verdicts.py` may reference `ground_truth.db` (enforced by `backend/tests/architecture/test_architecture.py`).
- **D-002 (Four-process split):** Simulator (`8002`), Edge (`8001`), Core API (`8000`), and Frontend (`3000`) run as separate processes with no shared in-memory state (TR-ARC-01, TR-ARC-03).
