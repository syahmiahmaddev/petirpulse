"""Work-order REST API (FR-WO-01 to FR-WO-04, FR-WO-07, FR-WO-08).

Endpoints:
- POST /api/work-orders             create a work order for an issue
- PATCH /api/work-orders/{id}       change state (valid transitions only)
- POST /api/work-orders/{id}/feedback   record a technician finding

PATCH to FIXED records ``fixed_at``; the simulator repair call and recovery
confirmation belong to the work-order lifecycle in Phase 3. This router only
owns transitions and feedback so the trial orchestrator stays the sole creator.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api.errors import APIError
from backend.app.config import load_config
from backend.app.db import get_session
from backend.app.learning import LearningLoop
from backend.app.models import Issue, WorkOrder
from backend.app.repositories.work_orders import (
    InvalidTransitionError,
    WorkOrderRepository,
)
from backend.app.summaries import ensure_work_order_summary
from backend.app.trial.schemas import Verdict

router = APIRouter(tags=["work-orders"])

WorkOrderState = Literal["OPEN", "IN_PROGRESS", "FIXED", "CLOSED", "REJECTED"]


class WorkOrderCreateRequest(BaseModel):
    issue_id: int
    state: WorkOrderState = "OPEN"


class WorkOrderPatchRequest(BaseModel):
    state: WorkOrderState


class FeedbackRequest(BaseModel):
    confirmed_cause: str = Field(min_length=1)
    notes: str = ""
    false_alarm: bool = False
    features: dict[str, Any] = Field(default_factory=dict)


class WorkOrderResponse(BaseModel):
    id: int
    issue_id: int
    state: WorkOrderState
    created_at: datetime
    sent_at: datetime | None
    fixed_at: datetime | None
    recovered_at: datetime | None
    summary_en: str | None
    summary_ms: str | None


class FeedbackResponse(BaseModel):
    id: int
    work_order_id: int
    confirmed_cause: str
    notes: str
    false_alarm: bool
    features: dict[str, Any]
    created_at: datetime


def _to_response(order: WorkOrder) -> WorkOrderResponse:
    return WorkOrderResponse(
        id=order.id,
        issue_id=order.issue_id,
        state=order.state,  # type: ignore[arg-type]
        created_at=order.created_at,
        sent_at=order.sent_at,
        fixed_at=order.fixed_at,
        recovered_at=order.recovered_at,
        summary_en=order.summary_en,
        summary_ms=order.summary_ms,
    )


@router.post("/api/work-orders", response_model=WorkOrderResponse)
def create_work_order(
    payload: WorkOrderCreateRequest,
    session: Annotated[Session, Depends(get_session)],
) -> WorkOrderResponse:
    repo = WorkOrderRepository(session)
    existing = repo.open_for_issue(payload.issue_id)
    if existing is not None:
        return _to_response(existing)
    if payload.state != "OPEN":
        raise APIError(
            422,
            "invalid_state",
            "a new work order must start in OPEN state",
            {"state": payload.state},
        )
    order = repo.ensure_open(payload.issue_id)
    return _to_response(order)


@router.patch("/api/work-orders/{work_order_id}", response_model=WorkOrderResponse)
def patch_work_order(
    work_order_id: int,
    payload: WorkOrderPatchRequest,
    session: Annotated[Session, Depends(get_session)],
) -> WorkOrderResponse:
    repo = WorkOrderRepository(session)
    order = repo.get(work_order_id)
    if order is None:
        raise APIError(404, "work_order_not_found", f"work order {work_order_id} does not exist")
    try:
        order = repo.transition(order, payload.state)
    except InvalidTransitionError as exc:
        raise APIError(
            409, "invalid_transition", str(exc), {"from": order.state, "to": payload.state}
        ) from exc
    return _to_response(order)


@router.post("/api/work-orders/{work_order_id}/feedback", response_model=FeedbackResponse)
def record_feedback(
    work_order_id: int,
    payload: FeedbackRequest,
    session: Annotated[Session, Depends(get_session)],
) -> FeedbackResponse:
    repo = WorkOrderRepository(session)
    order = repo.get(work_order_id)
    if order is None:
        raise APIError(404, "work_order_not_found", f"work order {work_order_id} does not exist")
    issue = session.get(Issue, order.issue_id)
    if issue is None:
        raise APIError(
            404,
            "issue_not_found",
            f"issue {order.issue_id} for work order {work_order_id} does not exist",
        )
    # Auto-compute reference-case features from the issue when the caller did
    # not supply them, so the learning loop always has a consistent vector.
    features = dict(payload.features)
    if not features:
        features = LearningLoop(session).features_for_issue(issue)
        features["confirmed_cause"] = payload.confirmed_cause
        features["false_alarm"] = payload.false_alarm
    feedback = repo.record_feedback(
        order,
        confirmed_cause=payload.confirmed_cause,
        notes=payload.notes,
        false_alarm=payload.false_alarm,
        features=features,
    )
    return FeedbackResponse(
        id=feedback.id,
        work_order_id=feedback.work_order_id,
        confirmed_cause=feedback.confirmed_cause,
        notes=feedback.notes,
        false_alarm=feedback.false_alarm,
        features=feedback.features_json,
        created_at=feedback.created_at,
    )


@router.post("/api/work-orders/{work_order_id}/summary", response_model=WorkOrderResponse)
async def generate_work_order_summary(
    work_order_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> WorkOrderResponse:
    """Generate (or return cached) technician summaries for a work order (FR-WO-08)."""
    repo = WorkOrderRepository(session)
    order = repo.get(work_order_id)
    if order is None:
        raise APIError(404, "work_order_not_found", f"work order {work_order_id} does not exist")

    issue = session.get(Issue, order.issue_id)
    if issue is None:
        raise APIError(
            404,
            "issue_not_found",
            f"issue {order.issue_id} for work order {work_order_id} does not exist",
        )

    trial = repo.latest_trial_for_issue(order.issue_id)
    verdict = None
    if trial is not None and trial.verdict_json:
        try:
            verdict = Verdict.model_validate(trial.verdict_json)
        except (ValueError, TypeError):
            verdict = None

    cfg = load_config()
    provider = None
    try:
        from backend.app.trial.llm import build_provider

        provider = build_provider(cfg)
    except (RuntimeError, ValueError, ImportError):
        provider = None

    await ensure_work_order_summary(
        session,
        order,
        issue=issue,
        verdict=verdict,
        provider=provider,
        cfg=cfg,
    )
    return _to_response(order)
