"""Work-order endpoints (FR-WO-01..07)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.schemas import FeedbackRequest, WorkOrderCreate, WorkOrderPatch
from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.events import HUB, ISSUES
from backend.app.models import Feedback, WorkOrder
from backend.app.repositories.work_orders import WorkOrderRepository
from backend.app.services.work_orders import ACTIVE_STATES, WorkOrderService

router = APIRouter(prefix="/api/work-orders", tags=["work-orders"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


def sim_http_client() -> httpx.Client:
    """Client bound to the simulator base URL; overridable in tests."""
    base = os.getenv("SIM_URL") or load_config().env.sim_url
    return httpx.Client(base_url=base, timeout=5.0)


SimClientDep = Annotated[httpx.Client, Depends(sim_http_client)]


def _aware_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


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


@router.get("")
def list_work_orders(
    session: SessionDep,
    cfg: ConfigDep,
    active: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    """Work orders for the technician phone, newest first.

    ``active=true`` (the default) keeps only orders still to be worked on.
    """
    query = select(WorkOrder).order_by(WorkOrder.id.desc()).limit(max(1, min(limit, 200)))
    if active:
        query = query.where(WorkOrder.state.in_(ACTIVE_STATES))
    service = WorkOrderService(session, cfg)
    orders = [service.to_dict(order) for order in session.scalars(query)]
    return {"work_orders": orders, "count": len(orders)}


@router.post("/{order_id}/delivered")
def mark_delivered(order_id: int, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """FR-NET-07: the technician's phone confirms it received the order.

    The first confirmation sets ``sent_at``; later ones change nothing, so the
    delivery latency shown on the dashboard is the first arrival.
    """
    order = session.get(WorkOrder, order_id)
    if order is None:
        raise ApiError(404, "not_found", f"work order {order_id} does not exist")
    first = order.sent_at is None
    order = WorkOrderRepository(session).mark_sent(order)
    service = WorkOrderService(session, cfg)
    out = service.to_dict(order)
    created = _aware_dt(order.created_at)
    sent = _aware_dt(order.sent_at)
    out["delivery_s"] = round((sent - created).total_seconds(), 2) if created and sent else None
    out["delivery_target_s"] = cfg.network.phone_delivery_target_s
    if first:
        HUB.publish(ISSUES, "work_order_delivered", out)
    return out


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
