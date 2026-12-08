# PetirPulse Demo Checklist (TR-DEP-02)

- [ ] All four services start cleanly via `./scripts/dev.sh` (sim :8002, edge :8001, core :8000, frontend :3000)
- [ ] Clean scenario loads via `./scripts/reset.sh`
- [ ] Automated tests AT-01 to AT-11 pass with fixed seeds
- [ ] Real 5G phone opens `/phone` and receives a work order within 10 s (AT-12 manual check)
- [ ] `LLM_API_KEY` set in `.env` (not committed to git)
- [ ] Real cached verdicts generated via `scripts/build_cached_verdicts.py` into `backend/app/trial/cached/verdicts.json`
- [ ] Offline demo run passed with internet disconnected (`cached` badges visible)
- [ ] Backup screen recording prepared
