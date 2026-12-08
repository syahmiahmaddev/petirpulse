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
def list_issues(session: SessionDep) -> dict[str, Any]:
    """FR-RK-05: open issues, best score first, then by failure risk."""
    ranked = issue_service.ranked_issues(session)
    return {
        "issues": [issue_service.summary(issue) for issue in ranked],
        "count": len(ranked),
        "override_rate": issue_service.override_rate(session),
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
