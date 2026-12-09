"""Work-order endpoints (FR-WO-01..07)."""

from __future__ import annotations

import os
from datetime import UTC
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.api.schemas import FeedbackRequest, WorkOrderCreate, WorkOrderPatch
from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.models import Feedback, WorkOrder
from backend.app.services.work_orders import WorkOrderService

router = APIRouter(prefix="/api/work-orders", tags=["work-orders"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


def sim_http_client() -> httpx.Client:
    """Client bound to the simulator base URL; overridable in tests."""
    base = os.getenv("SIM_URL") or load_config().env.sim_url
    return httpx.Client(base_url=base, timeout=5.0)


SimClientDep = Annotated[httpx.Client, Depends(sim_http_client)]


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC).isoformat()
        if value.tzinfo is None
        else value.astimezone(UTC).isoformat()
    )


@router.post("", status_code=201)
def create_work_order(body: WorkOrderCreate, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    order = WorkOrderService(session, cfg).create(body.issue_id, body.summary_en, body.summary_ms)
    return WorkOrderService(session, cfg).to_dict(order)


@router.get("/{order_id}")
def get_work_order(order_id: int, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    order = session.get(WorkOrder, order_id)
    if order is None:
        raise ApiError(404, "not_found", f"work order {order_id} does not exist")
    return WorkOrderService(session, cfg).to_dict(order)


@router.patch("/{order_id}")
def patch_work_order(
    order_id: int, body: WorkOrderPatch, session: SessionDep, cfg: ConfigDep, http: SimClientDep
) -> dict[str, Any]:
    """Change the state. ``FIXED`` triggers the simulator repair (FR-WO-03)."""
    service = WorkOrderService(session, cfg)
    order = service.transition(order_id, body.state, http)
    return service.to_dict(order)


@router.post("/{order_id}/feedback", status_code=201)
def submit_feedback(
    order_id: int, body: FeedbackRequest, session: SessionDep, cfg: ConfigDep
) -> dict[str, Any]:
    """FR-WO-07: a technician finding. It becomes a reference case, never a retrain."""
    order = session.get(WorkOrder, order_id)
    if order is None:
        raise ApiError(404, "not_found", f"work order {order_id} does not exist")
    row = Feedback(
        work_order_id=order_id,
        confirmed_cause=body.confirmed_cause,
        notes=body.notes,
        false_alarm=body.false_alarm,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return {
        "id": row.id,
        "work_order_id": order_id,
        "confirmed_cause": row.confirmed_cause,
        "notes": row.notes,
        "false_alarm": row.false_alarm,
        "created_at": _iso(row.created_at),
        "usage": "reference case only; no model is retrained (TR-AI-12)",
    }


__all__ = ["router", "sim_http_client"]
