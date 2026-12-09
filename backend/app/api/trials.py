
"""Trial API endpoints for SIDANG MESIN Phase 6."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.models import Issue, Trial
from backend.app.rate_limit import RateLimited
from backend.app.trial.llm import build_provider, LLMProviderError
from backend.app.trial.orchestrator import run_trial, TrialRateLimitError

router = APIRouter(prefix="/api", tags=["trials"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]

trial_rate_limit = RateLimited("trial rate limit exceeded")

_in_flight: set[int] = set()


def _trial_dict(trial: Trial) -> dict[str, Any]:
    return {
        "trial_id": trial.id,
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
        "finished_at": (
            trial.finished_at.isoformat() if trial.finished_at else None
        ),
        "packet": trial.packet_json,
        "prosecutor": trial.prosecutor_json,
        "defence": trial.defence_json,
        "witness": trial.witness_json,
        "verdict": trial.verdict_json,
        "timings": trial.timings_json,
        "error": trial.error,
    }


@router.post(
    "/issues/{issue_id}/trial",
    dependencies=[Depends(trial_rate_limit)],
    status_code=200,
)
async def start_trial(
    issue_id: int,
    session: SessionDep,
    cfg: ConfigDep,
) -> dict[str, Any]:

    if not cfg.trial_enabled:
        raise ApiError(
            409,
            "trial_disabled",
            "the trial is disabled because TRIAL_ENABLED is false",
            {"issue_id": issue_id},
        )

    issue = session.get(Issue, issue_id)

    if issue is None:
        raise ApiError(
            404,
            "issue_not_found",
            f"issue {issue_id} does not exist",
            {"issue_id": issue_id},
        )

    if issue_id in _in_flight:
        raise ApiError(
            409,
            "trial_in_progress",
            "a trial is already running for this issue",
            {"issue_id": issue_id},
        )

    _in_flight.add(issue_id)

    try:
        try:
            provider = build_provider(cfg)
        except LLMProviderError:
            raise ApiError(
                503,
                "llm_unavailable",
                "the configured LLM provider is unavailable",
            ) from None

        try:
            result = await run_trial(
                session,
                issue,
                provider,
                cfg,
            )
        except TrialRateLimitError:
            raise ApiError(
                429,
                "rate_limited",
                "the trial rate limit has been reached",
            ) from None

        return {
            "trial_id": result.trial_id,
            "issue_id": issue.id,
            "disposition": result.disposition.value,
            "review_flag": result.review_flag,
            "cached": result.cached,
            "mock": result.mock,
            "verdict": (
                result.verdict.model_dump(mode="json")
                if result.verdict is not None
                else None
            ),
            "work_order_id": result.work_order_id,
            "ticket_ids": list(result.ticket_ids),
            "error": result.error,
        }

    finally:
        _in_flight.discard(issue_id)


@router.get("/trials/{trial_id}")
def get_trial(
    trial_id: int,
    session: SessionDep,
) -> dict[str, Any]:

    trial = session.get(Trial, trial_id)

    if trial is None:
        raise ApiError(
            404,
            "trial_not_found",
            f"trial {trial_id} does not exist",
            {"trial_id": trial_id},
        )

    return _trial_dict(trial)


__all__ = ["router", "trial_rate_limit", "_in_flight"]
