"""Issue endpoints: the ranked list, issue detail and operator overrides."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.api.schemas import OverrideRequest
from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.models import Issue
from backend.app.services import issues as issue_service

router = APIRouter(prefix="/api/issues", tags=["issues"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


@router.get("")
def list_issues(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """FR-RK-05: open issues, best score first, then by failure risk.

    The ranking weights travel with the list so the dashboard can explain a
    position without hard-coding them in the frontend (TR-ARC-06, AI_CODING_RULES
    rule 6). They are read from config on every call, never cached.
    """
    ranked = issue_service.ranked_issues(session)
    trials = issue_service.latest_trials(session, [issue.id for issue in ranked])
    return {
        "issues": [issue_service.summary(issue, trial=trials.get(issue.id)) for issue in ranked],
        "count": len(ranked),
        "override_rate": issue_service.override_rate(session),
        "weights": dict(cfg.ranking.weights),
    }


@router.get("/{issue_id}")
def get_issue(issue_id: int, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    issue = session.get(Issue, issue_id)
    if issue is None:
        raise ApiError(404, "not_found", f"issue {issue_id} does not exist")
    return issue_service.issue_detail(session, issue, cfg)


@router.post("/{issue_id}/override", status_code=201)
def override_issue(issue_id: int, body: OverrideRequest, session: SessionDep) -> dict[str, Any]:
    """FR-WO-05: approve, reject or override with a reason."""
    row = issue_service.apply_override(session, issue_id, body.action, body.reason, body.new_cause)
    return {
        "id": row.id,
        "issue_id": row.issue_id,
        "action": row.action,
        "new_cause": row.new_cause,
        "reason": row.reason,
        "ts": row.ts.isoformat(),
        "override_rate": issue_service.override_rate(session),
    }


__all__ = ["router"]
