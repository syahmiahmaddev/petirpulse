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

## Prompt 4 Dashboard Decisions

- **D-003 (`GET /api/assets/{id}` added for FR-UI-02):** FR-UI-02 requires a sensor
  health list with trust status and reasons on the asset screen, but the `sensors`
  table was written by ingest and never read back, and no REST route exposed it.
  The edge emits a `sensor_status` frame **only when a channel's trust changes**
  (`backend/edge/sensor_doctor.py`), so a live-stream-only list would stay
  permanently empty for healthy assets — the ones an operator most needs to see
  are healthy. A read-only `GET /api/assets/{id}` was therefore added to
  `backend/app/api/assets.py`. It adds no business logic and changes no existing
  response shape. The live `sensor_status` frames are still merged on top, so a
  trust change appears without a reload (FR-RK-07).
- **D-004 (SPD thresholds exposed, not hard-coded):** `SpdLifeBar` needs the
  warning and critical marks, which live in `config/config.yaml`
  (`surge.spd_warning_pct` / `spd_critical_pct`). `GET /api/assets` returns only a
  computed `spd_status`, so the component previously defaulted to 70/85 in
  frontend code, conflicting with rule 6 ("every number is configurable, never in
  code"). The asset-detail response now carries both thresholds from config and the
  component takes them as required props.
- **D-005 (Residual band sigma comes from issue evidence):** The chart's `k x sigma`
  band needs the edge's *training* sigma. `/timeline` does not return it; it appears
  in `GET /api/issues/{id}` under `evidence.residual_stats` (`sigma`, `k_sigma`).
  The asset screen reads it from there. When no issue exists, or no sigma was
  published, **no band is drawn** and the chart says so. Sigma is never derived in
  the browser from residuals: a client-side standard deviation is not the edge's
  training sigma and could disagree with the drift rule that raised the issue.
- **D-006 (WebSocket event types are snake_case):** Live frames on `/ws/stream`,
  `/ws/issues` and `/ws/network` use snake_case `type` values (`reading_summary`,
  `surge_event`, `dose_update`, `sensor_status`, `issue_created`, `issue_updated`,
  `link_status`, `byte_counter`, `work_order_created`, `work_order_updated`) as
  published by `backend/app/services/ingest.py` and `work_orders.py`. The
  pre-existing `frontend/lib/types.ts` declared PascalCase `MessageKind` values,
  which no live frame matches; it was corrected against captured frames.
- **D-007 (Stale local database migrated in place):** The developer database in
  `data/` predated `surge_events.event_id` and `issues.evidence_json`, so the core
  API returned 500 on `/api/issues`. `create_all` does not alter existing tables.
  The two columns were added with `ALTER TABLE ... ADD COLUMN` rather than
  deleting the file, preserving existing rows. `scripts/reset.sh` remains the
  sanctioned way to rebuild from scratch (TR-REL-04).

