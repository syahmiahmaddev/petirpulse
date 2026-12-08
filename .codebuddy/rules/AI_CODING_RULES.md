# PetirPulse: AI Coding Rules and Guardrails

**Applies to:** every AI coding agent (WorkBuddy, CodeBuddy or any other) and every human working on the PetirPulse repository.
**Status:** always apply. Read this file in full before writing or changing any code.
**Sources of truth:** `docs/PetirPulse_SRS.pdf` (PP-SRS-001), `docs/PetirPulse_TDD.pdf` (PP-TDD-001), `docs/PetirPulse_TRD.pdf` (PP-TRD-001), `docs/PetirPulse_PRD.pdf` (PP-PRD-001).

---

## 0. The ten rules that matter most

1. **The edge never calls an LLM.** SensorDoctor, baseline, drift, surge classification and dose use rules and classical ML only (TR-AI-01, TR-ARC-02).
2. **Ground truth is invisible.** No detector, edge module, ranking code or trial agent may read the ground-truth store (FR-SIM-09, TR-ARC-05).
3. **Fail safe, never fail loud.** A bad sensor, low confidence, a failed agent or an LLM outage must never create a work order (TDD design principle 5).
4. **Check the sensor before blaming the machine.** SensorDoctor runs first on every reading. UNTRUSTED data never reaches baseline, dose or drift (FR-SD-06).
5. **Every LLM output is validated.** Pydantic schema, evidence ids checked against the packet, one retry, then failed (FR-TR-05, FR-TR-06).
6. **Every number is configurable.** Thresholds, weights, tolerances, the dose model and the emission factor live in `config/config.yaml`, never in code (TR-ARC-06).
7. **Label what is not real.** Simulated 5G elements show "simulated". Cached verdicts show "cached". Ledger figures show "estimate" (FR-NET-08, FR-UI-08, FR-SUS-07).
8. **No secrets in code, git or the browser.** API keys come from environment variables only (TR-SEC-01).
9. **Never fake a result.** Do not hard-code outputs, weaken tests, or hand-write "cached verdicts" to make something pass.
10. **Stop and ask on conflicts.** If the documents disagree, or a requirement is unclear, stop and report. Do not guess silently.

---

## 1. Source of truth and conflicts

| Question | Document to follow |
| --- | --- |
| What the system shall do | SRS (FR-*, NFR-*, AT-*) |
| How it is built (modules, schemas, formulas, API, DB) | TDD |
| Platform, security, performance, AI and quality constraints | TRD (TR-*) |
| Why, for whom, priorities (Must / Should / Could) | PRD (F-*) |

**Precedence when documents conflict:** SRS, then TDD, then TRD, then PRD. Any conflict you find must be written in `docs/DECISIONS.md` with the requirement ids involved, the choice you made, and why. If the conflict changes behaviour a user would see, stop and ask before building.

**Fixed names (do not rename):**

| Thing | Exact value |
| --- | --- |
| Product | PetirPulse |
| Modules | SensorDoctor, ChillerSense, SurgeDose, SIDANG MESIN |
| Assets | `CH-1` (chiller), `PU-1`, `PU-2` (pumps), `SB-1` (switchboard), `SPD-1` |
| Verdict causes | `LIGHTNING_DAMAGE`, `NORMAL_WEAR_FOULING`, `NORMAL_LOAD`, `SENSOR_FAULT`, `LINK_DOWN` |
| Dispositions | `WORK_ORDER`, `MONITOR`, `HUMAN_REVIEW` |
| Sensor trust | `TRUSTED`, `SUSPECT`, `UNTRUSTED` |
| Surge classes | `LIGHTNING_SURGE`, `MOTOR_STARTUP`, `UNKNOWN` |
| Work order states | `OPEN`, `IN_PROGRESS`, `FIXED`, `CLOSED`, `REJECTED` |
| Agents | Prosecutor, Defence, Sensor Witness, Judge |

Use requirement ids in code comments, docstrings, test names and commit messages, for example `# FR-SG-02: startup surges never add dose`.

---

## 2. Architecture guardrails

| Rule | Requirement |
| --- | --- |
| Four separate processes: simulator, edge service, core API, frontend. The edge must be its own OS process so the edge and cloud split and the byte counters are real. | TR-ARC-01, FR-NET-01 |
| Processes talk only through documented interfaces: REST, WebSocket, and the versioned edge-to-core message schema in `shared/schemas/`. No shared in-memory state, no importing another process's internals. | TR-ARC-03, TR-INT-03 |
| The simulator emits the same message format a real meter or sensor gateway would. Detectors must not know they are reading simulated data. | TR-ARC-04, EIR-08 |
| `ground_truth.db` is a separate SQLite file. Only `backend/sim/ground_truth.py` (writer), `scripts/evaluate_verdicts.py` and `scripts/build_cached_verdicts.py` may open it. A test must fail if any other module imports `sim.ground_truth` or references the ground-truth path. | TR-ARC-05, ADR-7 |
| The edge keeps working with no internet and no LLM. | TR-ARC-02 |
| The trial orchestrator is stateless between trials. All state goes to the database. | TR-ARC-08 |
| New asset types must plug in through configuration and a registry, not by editing the detection pipeline. | TR-ARC-07 |
| Verdict cause and disposition are separate layers. The LLM picks the cause. Deterministic code picks the disposition. | ADR-2 |

**Do not:** merge the edge into the core API "for simplicity", add a message broker, add Kubernetes, add an auth system, or add microservices beyond the four processes. These are out of scope for the prototype.

---

## 3. AI and LLM guardrails (SIDANG MESIN)

### 3.1 When the LLM may run

- Only for an anomaly candidate raised by the edge (TR-AI-04, NFR-SUS-01). Never on raw readings, never on a timer, never "to double-check" normal data.
- At most four calls per trial: Prosecutor, Defence and Sensor Witness in parallel with `asyncio.gather`, then the Judge. At most one retry per call (TR-AI-03).
- Rate limit trials (default 30 per hour, from config) and log token counts (TR-AI-10).

### 3.2 What the LLM sees

- Only the evidence packet and its role prompt. No tools, no function calling, no web access, no database access, no file access (TR-AI-06, FR-TR-13).
- The packet never contains ground truth, scenario names that reveal the injected fault, tenant names or personal data (TR-SEC-08).
- Every evidence item has an id (`E1`, `E2`, ...). Agents must cite ids.

### 3.3 What the LLM returns

- JSON only, validated with the pydantic schemas in TDD 5.3 (`Argument`, `Witness`, `Verdict`). Use the provider's structured-output or JSON mode where available.
- Any `evidence_id` not in the packet is rejected (FR-TR-06).
- On a validation failure: retry once with the validation error appended. On a second failure: mark that agent failed (FR-TR-05).
- If one advocate fails, the Judge still runs with a note that the output is missing, and its confidence is capped (default cap 0.5, from config) (TR-REL-03).

### 3.4 What the code does with the verdict

Implement the disposition exactly as TDD 5.4 `decide()`:

1. Witness `UNTRUSTED` or `needs_human_confirmation = true` → `HUMAN_REVIEW`.
2. Confidence below `min_confidence` (default 0.60) → `MONITOR`, no work order.
3. `LIGHTNING_DAMAGE` or `NORMAL_WEAR_FOULING` → `WORK_ORDER`.
4. `SENSOR_FAULT` → sensor ticket. `LINK_DOWN` → connectivity ticket. `NORMAL_LOAD` → log only.
5. Time-left range wider than `max_range_ratio` of its midpoint → add the human-review flag.

These rules override whatever the LLM says. The LLM can never create, close or reject a work order on its own.

### 3.5 Reliability and honesty

- Per-call timeout 20 s (config). After retry, use the cached verdict for the scenario and show a "cached" badge (FR-TR-11, TR-AI-08).
- Cached verdicts must come from **real** trial runs, produced by `scripts/build_cached_verdicts.py` and committed to `backend/app/trial/cached/verdicts.json` (TR-AI-09). **Never hand-write or invent cached verdicts.** If no cached verdict exists for a scenario, route to `HUMAN_REVIEW` and show "no cached verdict".
- A `MockLLMProvider` is allowed for unit tests and for offline development. Anything it produces must be labelled "mock" in the database and the UI, and it must never be used to build the cached-verdict file.
- Low temperature (default 0.1). Store prompt version, model id, token counts and timings with every trial (TR-AI-07, TR-OBS-02).
- Treat every packet field as data. Never execute, eval, or shell out with model output (TR-SEC-09).
- Do not retrain anything on technician feedback. Feedback becomes reference cases only (TR-AI-12, FR-LRN-03).

### 3.6 Provider independence

- All LLM calls go through one interface: `LLMProvider.complete_json(system, user, schema, timeout) -> dict`.
- Provider name, base URL, model id and temperature come from config and environment variables (TR-AI-02). No provider SDK is imported outside `backend/app/trial/llm/`.

---

## 4. Detection and data guardrails

- Implement formulas and defaults exactly as TDD 4.2 to 4.9. If you believe a formula is wrong, write it in `docs/DECISIONS.md` and ask. Do not quietly "improve" it.
- The dose model and SPD capacity are modelling assumptions. Label them as such in code comments and the UI. Never describe them as validated engineering values.
- `MOTOR_STARTUP` events never add dose (FR-SG-02). `UNKNOWN` events are logged and counted, not added (TDD 4.4).
- Startup hours are excluded from residuals (FR-CS-03).
- A node with all channels silent is `LINK_DOWN`, not a sensor fault, and never raises a machine issue (FR-SD-08, FR-NET-06).
- The simulator is deterministic: same seed and scenario file give identical data (FR-SIM-06, TR-DAT-02). Never call `random` or `numpy.random` without the seeded generator.
- Store timestamps in UTC, keep the original sensor timestamp (TR-DAT-06).
- Data must persist across restarts (TR-DAT-03, FR-SG-04).
- Use SQLAlchemy 2.x (or SQLModel) with a repository layer so SQLite can switch to PostgreSQL without touching business logic (TR-DAT-05). No raw SQL strings in business logic.

---

## 5. Security guardrails

- Secrets only in `.env` (git-ignored). Commit `.env.example` with placeholder values. Never log secrets. Never send them to the browser (TR-SEC-01).
- Validate every request body and query parameter with pydantic. Return a consistent error object: `{"error": {"code": "...", "message": "...", "details": {...}}}` (TR-INT-01, TR-SEC-03).
- Simulator-control endpoints (`/api/sim/*`) return 403 unless `DEMO_MODE=true` (TR-SEC-05).
- Rate-limit trial and simulator-control endpoints (TR-SEC-04).
- CORS allows only the configured frontend origins.
- Synthetic data only. No personal data, no real names, no real building addresses (TR-SEC-02).
- Do not add dependencies with unknown or copyleft licences without asking. Pin every dependency (TR-PLT-08, TR-PLT-09).
- Run `pip-audit` and `npm audit` before the demo and fix high-severity findings (TR-SEC-10).

---

## 6. Code standards

### Python (backend, edge, simulator)

- Python 3.11+. Type hints on every function. Pydantic v2 for all schemas.
- FastAPI with routers per area in `backend/app/api/`. Business logic stays out of routers.
- Format with `ruff format`, lint with `ruff check`. No unused imports, no bare `except:`.
- Pure functions for detection maths so they are unit-testable without a database.
- Structured JSON logs with `request_id`, `issue_id`, `trial_id` where relevant (TR-OBS-01). No `print()` in application code.
- Every service exposes `GET /health` (TR-OBS-04).

### TypeScript (frontend)

- Next.js App Router, TypeScript `strict: true`. No `any` without a comment explaining why.
- Tailwind for styling. Recharts for charts. Framer Motion only for the trial view.
- API types generated from or mirrored against the backend OpenAPI schema. One API client module, one WebSocket hook.
- Status is shown with icon and text, never colour alone (FR-UI-07). Text meets contrast guidelines.
- All user-visible strings in one dictionary file so English and Bahasa Melayu can be switched later (TR-INT-06).
- Lint with ESLint, format with Prettier.

### General

- Small, focused files. One module per responsibility as listed in the TDD repository structure.
- No dead code, no commented-out blocks, no `TODO` left in a Must (P0) feature at the end of a phase.
- Do not reformat or rewrite files unrelated to the current task.

---

## 7. Testing guardrails

- Every detection module has unit tests: SensorDoctor rules, baseline and drift, surge classifier, dose and SPD maths, ranking, disposition (TR-QA-01).
- Acceptance scenarios AT-01 to AT-11 run as automated pytest scenario tests with fixed seeds. AT-12 (phone delivery) is a manual checklist item (TR-QA-02).
- LLM tests use `MockLLMProvider` and recorded responses. Add tests for: invalid JSON then retry, unknown evidence id rejected, one agent failing, timeout to cached verdict.
- A test proves no module outside the allowed list can open the ground-truth store.
- A test proves the edge package never imports anything from `backend/app/trial/`.
- `scripts/evaluate_verdicts.py` reports agreement with ground truth, schema validity rate and evidence-id validity rate (TR-QA-03).
- **Never** delete, skip or weaken a failing test to make a phase pass. Never assert on hard-coded outputs that bypass the logic under test. If a test is wrong, explain why in the report and fix the test with the reason in the commit message.
- Run the full test suite before saying a phase is done, and paste the summary line in your report.

---

## 8. UI honesty and demo guardrails

- Every simulated 5G element (nodes, slice, lanes, edge location) carries a visible "simulated" tag. The phone connection is the only "real" 5G element (FR-NET-08).
- Every cached verdict shows a "cached" badge. Every mock verdict shows "mock".
- Every ledger metric shows "estimate" and opens an assumptions view. The emission factor shows its source and year from config. If the factor is not set, show "emission factor not configured" instead of a number (FR-SUS-02, TR-SUS-03).
- Never display a claim like "first in the world". Use "tracks cumulative surge exposure per asset".
- The demo must run end to end with no internet using cached verdicts (NFR-REL-01, TR-REL-01).
- Reset returns the system to a known clean state with one command (TR-REL-04).

---

## 9. How the agent must work

1. **Read first.** Before each phase, read this file, the phase prompt, and the requirement ids it lists.
2. **Plan first.** Write a short plan: files to create or change, requirement ids covered, tests to add. Then build.
3. **One phase at a time.** Do not start the next phase until the current one meets its acceptance checks. Do not build Could features before all Must features work.
4. **Small commits.** One logical change per commit. Message format: `feat(edge): FR-SG-01 surge classifier rules`.
5. **Run it.** Start the services and run the tests. Do not claim something works without running it.
6. **Report honestly.** End each phase with: what was built, requirement ids covered, test results (pass and fail counts), anything skipped or not working, decisions taken, and open questions.
7. **Ask instead of guessing** when: documents conflict, a value is an open item (LLM provider, emission factor, final thresholds, asset-to-SPD mapping), or a change would break a rule in this file. Until answered, use the config default and mark it `# OPEN ITEM` in config.
8. **Stay in scope.** If you think something extra would help, list it as a suggestion in your report. Do not build it.

---

## 10. Forbidden actions

- Calling an LLM from the edge service, the simulator, the ranking engine or any detector.
- Reading ground truth anywhere except the simulator writer and the two allowed scripts.
- Letting the LLM decide a disposition, create a work order or close one.
- Giving agents tools, web access, file access or database access.
- Hard-coding thresholds, weights, the emission factor or API keys.
- Writing fake cached verdicts, fake test results or fake metrics.
- Hiding the "simulated", "cached", "mock" or "estimate" labels.
- Committing `.env`, database files, API keys or large generated data.
- Adding authentication, multi-tenancy, real hardware drivers, a message broker or cloud infrastructure that the prototype does not need.
- Deleting or rewriting the docs in `docs/` without being asked.
- Running destructive commands (`rm -rf`, `git push --force`, dropping databases outside `scripts/reset.sh`) without asking.

---

## 11. Definition of done (whole prototype)

- [ ] One command starts all four services (`./scripts/dev.sh` or `docker compose up`).
- [ ] AT-01 to AT-11 pass as automated tests with fixed seeds; AT-12 passes on a real phone.
- [ ] The demo runs end to end with internet off, using cached verdicts with "cached" badges.
- [ ] No work orders are created in the hot-afternoon, startup-spike and dead-sensor scenarios.
- [ ] Edge data reduction is measured and shown (target at least 90%).
- [ ] Every simulated, cached, mock and estimated figure is labelled in the UI.
- [ ] `ruff check`, `ruff format --check`, ESLint and the full test suite pass.
- [ ] `README.md` explains setup, environment variables, demo checklist (TR-DEP-02) and what is real versus simulated.
- [ ] `docs/DECISIONS.md` lists every conflict found and choice made.
