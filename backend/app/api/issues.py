"""Issue and override REST API (FR-RK-06, FR-WO-05, FR-WO-06).

Endpoints:
- GET  /api/issues                 ranked issue list
- GET  /api/issues/{id}            issue detail
- POST /api/issues/{id}/override   approve, reject or override a verdict

Overrides require a reason and are stored; the override rate is returned with
issue detail (FR-WO-06).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.errors import APIError
from backend.app.db import get_session
from backend.app.models import Issue
from backend.app.repositories.overrides import OverrideRepository
from backend.app.repositories.work_orders import WorkOrderRepository

router = APIRouter(tags=["issues"])

OverrideAction = Literal["APPROVE", "REJECT", "OVERRIDE"]


class OverrideRequest(BaseModel):
    action: OverrideAction
    reason: str = Field(min_length=1)
    new_cause: str | None = None


class OverrideResponse(BaseModel):
    id: int
    issue_id: int
    trial_id: int | None
    action: OverrideAction
    new_cause: str | None
    reason: str
    ts: datetime


class IssueSummary(BaseModel):
    id: int
    asset_id: str
    kind: str
    failure_risk: float
    tenant_impact: float
    energy_waste: float
    score: float
    excess_kw: float
    time_left_low: float | None
    time_left_high: float | None
    status: str
    review_flag: bool
    created_at: datetime
    updated_at: datetime


class IssueDetail(IssueSummary):
    override_rate: float
    latest_trial_id: int | None


def _summary(issue: Issue) -> IssueSummary:
    return IssueSummary(
        id=issue.id,
        asset_id=issue.asset_id,
        kind=issue.kind,
        failure_risk=issue.failure_risk,
        tenant_impact=issue.tenant_impact,
        energy_waste=issue.energy_waste,
        score=issue.score,
        excess_kw=issue.excess_kw,
        time_left_low=issue.time_left_low,
        time_left_high=issue.time_left_high,
        status=issue.status,
        review_flag=issue.review_flag,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )


@router.get("/api/issues", response_model=list[IssueSummary])
def list_issues(
    session: Annotated[Session, Depends(get_session)],
) -> list[IssueSummary]:
    stmt = select(Issue).order_by(Issue.score.desc(), Issue.failure_risk.desc())
    issues = list(session.scalars(stmt))
    return [_summary(issue) for issue in issues]


@router.get("/api/issues/{issue_id}", response_model=IssueDetail)
def get_issue(
    issue_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> IssueDetail:
    issue = session.get(Issue, issue_id)
    if issue is None:
        raise APIError(404, "issue_not_found", f"issue {issue_id} does not exist")
    repo = WorkOrderRepository(session)
    latest_trial = repo.latest_trial_for_issue(issue_id)
    base = _summary(issue)
    return IssueDetail(
        **base.model_dump(),
        override_rate=repo.override_rate(),
        latest_trial_id=latest_trial.id if latest_trial else None,
    )


@router.post("/api/issues/{issue_id}/override", response_model=OverrideResponse)
def override_verdict(
    issue_id: int,
    payload: OverrideRequest,
    session: Annotated[Session, Depends(get_session)],
) -> OverrideResponse:
    issue = session.get(Issue, issue_id)
    if issue is None:
        raise APIError(404, "issue_not_found", f"issue {issue_id} does not exist")
    if payload.action == "OVERRIDE" and not payload.new_cause:
        raise APIError(
            422,
            "new_cause_required",
            "an OVERRIDE action must specify a new cause",
        )
    repo = WorkOrderRepository(session)
    latest_trial = repo.latest_trial_for_issue(issue_id)
    record = OverrideRepository(session).create(
        issue_id=issue_id,
        action=payload.action,
        reason=payload.reason,
        trial_id=latest_trial.id if latest_trial else None,
        new_cause=payload.new_cause,
    )
    return OverrideResponse(
        id=record.id,
        issue_id=record.issue_id,
        trial_id=record.trial_id,
        action=record.action,  # type: ignore[arg-type]
        new_cause=record.new_cause,
        reason=record.reason,
        ts=record.ts,
    )
