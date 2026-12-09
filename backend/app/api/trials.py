"""Trial endpoints (reserved for Phase 6) and their guards.

``POST /api/issues/{id}/trial`` answers 409 while the ``TRIAL_ENABLED`` flag is
off: the four-agent trial is built in Phase 6 and this endpoint must not pretend
to run it. It is rate limited like the simulator controls (TR-SEC-04).
``GET /api/trials/{id}`` reads a stored trial and is 404 until one exists.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.models import Trial
from backend.app.rate_limit import RateLimited

router = APIRouter(prefix="/api", tags=["trials"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]

trial_rate_limit = RateLimited("trial rate limit exceeded")


def _trial_dict(trial: Trial) -> dict[str, Any]:
    return {
        "id": trial.id,
        "issue_id": trial.issue_id,
        "disposition": trial.disposition,
        "review_flag": trial.review_flag,
        "cached": trial.cached,
        "mock": trial.mock,
        "model": trial.model,
        "prompt_version": trial.prompt_version,
        "tokens_in": trial.tokens_in,
        "tokens_out": trial.tokens_out,
        "started_at": trial.started_at.isoformat(),
        "finished_at": trial.finished_at.isoformat() if trial.finished_at else None,
        "packet": trial.packet_json,
        "arguments": {
            "prosecutor": trial.prosecutor_json,
            "defence": trial.defence_json,
            "witness": trial.witness_json,
        },
        "verdict": trial.verdict_json,
        "error": trial.error,
    }


@router.post("/issues/{issue_id}/trial", dependencies=[Depends(trial_rate_limit)], status_code=202)
def start_trial(issue_id: int, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    if not cfg.trial_enabled:
        raise ApiError(
            409,
            "trial_disabled",
            "the trial is not available yet (TRIAL_ENABLED is false)",
            {"issue_id": issue_id},
        )
    # Phase 6 wires the orchestrator here. Until then the flag being on is not a
    # reason to pretend a trial ran.
    raise ApiError(501, "not_implemented", "the trial orchestrator arrives in Phase 6")


@router.get("/trials/{trial_id}")
def get_trial(trial_id: int, session: SessionDep) -> dict[str, Any]:
    trial = session.get(Trial, trial_id)
    if trial is None:
        raise ApiError(404, "not_found", f"trial {trial_id} does not exist")
    return _trial_dict(trial)


__all__ = ["router", "trial_rate_limit"]
