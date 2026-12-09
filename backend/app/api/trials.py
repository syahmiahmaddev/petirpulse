"""SIDANG MESIN trial REST API (FR-TR-15, TR-ARC-01).

``POST /api/issues/{issue_id}/trial`` runs one trial synchronously with the
configured provider and returns its summary. ``GET /api/trials/{trial_id}``
returns the full persisted trial: packet, the four agent outputs, verdict,
flags and timings.

The routes only orchestrate: ``run_trial`` owns the trial flow and the
repositories own persistence. Side effects (work order, tickets) are created
there idempotently, never here.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.events import HUB
from backend.app.models import Issue, Trial, WorkOrder
from backend.app.rate_limit import RateLimited
from backend.app.services import issues as issue_service
from backend.app.services.work_orders import WorkOrderService
from backend.app.trial.llm import build_provider
from backend.app.trial.llm.base import LLMProviderError
from backend.app.trial.orchestrator import TrialRateLimitError, TrialResult, run_trial
from backend.app.trial.packet import EvidencePacket
from backend.app.trial.schemas import Disposition, Verdict

router = APIRouter(tags=["trials"])

# TR-SEC-04: trial starts share the per-caller budget of the other protected
# endpoints. Checked before the flag, so a refused call still counts.
trial_rate_limit = RateLimited("trial rate limit exceeded")

# One trial at a time per issue. In-process only, like the trial rate limiter:
# a second start returns 409 instead of racing the first run.
_in_flight: set[int] = set()
_in_flight_lock = threading.Lock()


def _begin_trial(issue_id: int) -> bool:
    with _in_flight_lock:
        if issue_id in _in_flight:
            return False
        _in_flight.add(issue_id)
        return True


def _end_trial(issue_id: int) -> None:
    with _in_flight_lock:
        _in_flight.discard(issue_id)


class TrialStartResponse(BaseModel):
    """Summary returned when a trial finishes."""

    trial_id: int
    issue_id: int
    disposition: Disposition
    review_flag: bool
    cached: bool
    mock: bool
    verdict: Verdict | None
    work_order_id: int | None
    ticket_ids: list[int]
    error: str | None


class TrialDetailResponse(BaseModel):
    """Full persisted trial, including every agent output."""

    trial_id: int
    issue_id: int
    disposition: Disposition
    review_flag: bool
    cached: bool
    mock: bool
    model: str
    prompt_version: str
    tokens_in: int
    tokens_out: int
    verdict: Verdict | None
    prosecutor: dict[str, Any] | None
    defence: dict[str, Any] | None
    witness: dict[str, Any] | None
    packet: dict[str, Any]
    timings: dict[str, Any] | None
    started_at: datetime
    finished_at: datetime | None
    error: str | None


async def _announce_started(issue: Issue, packet: EvidencePacket) -> None:
    """Broadcast ``TrialStarted`` before any agent call.

    The trial row does not exist yet, so this event carries no ``trial_id``.
    """
    HUB.publish(
        "issues",
        "TrialStarted",
        {
            "issue_id": issue.id,
            "asset_id": issue.asset_id,
            "kind": issue.kind,
            "started_at": datetime.now(UTC).isoformat(),
            "packet_items": len(packet.items),
        },
    )


async def _announce_verdict(issue: Issue, result: TrialResult) -> None:
    """Broadcast ``VerdictReady`` once the trial is persisted."""
    HUB.publish(
        "issues",
        "VerdictReady",
        {
            "trial_id": result.trial_id,
            "issue_id": issue.id,
            "asset_id": issue.asset_id,
            "disposition": result.disposition.value,
            "review_flag": result.review_flag,
            "cached": result.cached,
            "mock": result.mock,
            "verdict": result.verdict.model_dump(mode="json") if result.verdict else None,
            "work_order_id": result.work_order_id,
            "ticket_ids": list(result.ticket_ids),
            "error": result.error,
        },
    )


def _provider_or_503(cfg: AppConfig) -> Any:
    try:
        return build_provider(cfg)
    except LLMProviderError as exc:
        raise ApiError(
            503,
            "llm_unavailable",
            "the configured LLM provider is not ready",
            {"reason": str(exc)},
        ) from exc


@router.post(
    "/api/issues/{issue_id}/trial",
    response_model=TrialStartResponse,
    dependencies=[Depends(trial_rate_limit)],
)
async def start_trial(
    issue_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> TrialStartResponse:
    """Run one complete trial for an existing issue.

    The provider decides nothing: ``run_trial`` builds the packet, runs the four
    agents, lets deterministic ``decide()`` choose the disposition, and applies
    idempotent side effects.
    """
    cfg = load_config()
    if not cfg.trial_enabled:
        raise ApiError(
            409,
            "trial_disabled",
            "the trial is not available yet (TRIAL_ENABLED is false)",
            {"issue_id": issue_id},
        )

    issue = session.get(Issue, issue_id)
    if issue is None:
        raise ApiError(404, "issue_not_found", f"issue {issue_id} does not exist")

    if not _begin_trial(issue_id):
        raise ApiError(
            409,
            "trial_in_progress",
            f"a trial is already running for issue {issue_id}",
        )

    try:
        provider = _provider_or_503(cfg)
        try:
            result = await run_trial(
                session,
                issue,
                provider,
                cfg,
                on_started=_announce_started,
            )
        except TrialRateLimitError as exc:
            raise ApiError(429, "rate_limited", str(exc)) from exc
        except ValueError as exc:
            # The packet cannot be built (for example a missing asset row).
            raise ApiError(422, "issue_not_triable", str(exc)) from exc
    finally:
        _end_trial(issue_id)

    # The outcome moves the issue on: the ranked list and the asset page show the
    # disposition and the verdict's action instead of "awaiting trial".
    issue.status = result.disposition.value
    issue.review_flag = result.review_flag
    issue.updated_at = datetime.now(UTC)
    session.commit()
    await _announce_verdict(issue, result)
    latest = session.get(Trial, result.trial_id)
    HUB.publish("issues", "issue_updated", issue_service.summary(issue, trial=latest))
    if result.work_order_id is not None:
        # The trial raised a work order: push it to technician phones now
        # (FR-NET-07), the same frame a manual work order sends.
        order = session.get(WorkOrder, result.work_order_id)
        if order is not None:
            HUB.publish(
                "issues", "work_order_created", WorkOrderService(session, cfg).to_dict(order)
            )
    return TrialStartResponse(
        trial_id=result.trial_id,
        issue_id=issue_id,
        disposition=result.disposition,
        review_flag=result.review_flag,
        cached=result.cached,
        mock=result.mock,
        verdict=result.verdict,
        work_order_id=result.work_order_id,
        ticket_ids=list(result.ticket_ids),
        error=result.error,
    )


@router.get("/api/trials/{trial_id}", response_model=TrialDetailResponse)
def get_trial(
    trial_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> TrialDetailResponse:
    """Return one persisted trial with its agent outputs and timings."""
    trial = session.get(Trial, trial_id)
    if trial is None:
        raise ApiError(404, "trial_not_found", f"trial {trial_id} does not exist")

    verdict = Verdict.model_validate(trial.verdict_json) if trial.verdict_json else None
    return TrialDetailResponse(
        trial_id=trial.id,
        issue_id=trial.issue_id,
        disposition=Disposition(trial.disposition),
        review_flag=trial.review_flag,
        cached=trial.cached,
        mock=trial.mock,
        model=trial.model,
        prompt_version=trial.prompt_version,
        tokens_in=trial.tokens_in,
        tokens_out=trial.tokens_out,
        verdict=verdict,
        prosecutor=trial.prosecutor_json,
        defence=trial.defence_json,
        witness=trial.witness_json,
        packet=trial.packet_json,
        timings=trial.timings_json,
        started_at=trial.started_at,
        finished_at=trial.finished_at,
        error=trial.error,
    )


__all__ = ["router", "trial_rate_limit"]
