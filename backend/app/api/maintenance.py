"""Technician inspection records: log, list and compare (maintenance history).

POST  /api/assets/{asset_id}/maintenance   save one record, compared on save
GET   /api/assets/{asset_id}/maintenance   the asset's history, newest first
GET   /api/maintenance                     the newest records across all assets
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.events import HUB, ISSUES
from backend.app.rate_limit import RateLimited
from backend.app.repositories import ops
from backend.app.services import issues as issue_service
from backend.app.services import maintenance as service

router = APIRouter(tags=["maintenance"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]

# TR-SEC-04: writes from phones share one per-caller budget.
maintenance_rate_limit = RateLimited("maintenance rate limit exceeded")


class MaintenanceCreate(BaseModel):
    technician: str = Field(min_length=1, max_length=64)
    condition: Literal["GOOD", "FAIR", "POOR"]
    action_taken: Literal["INSPECTED", "CLEANED", "ADJUSTED", "REPAIRED", "REPLACED_PART"]
    notes: str = Field(default="", max_length=2000)
    vibration_mm_s: float | None = Field(default=None, ge=0, le=100)
    temp_c: float | None = Field(default=None, ge=-20, le=150)
    current_a: float | None = Field(default=None, ge=0, le=5000)
    work_order_id: int | None = None
    recorded_at: datetime | None = None


@router.post(
    "/api/assets/{asset_id}/maintenance",
    status_code=201,
    dependencies=[Depends(maintenance_rate_limit)],
)
def create_record(
    asset_id: str, body: MaintenanceCreate, session: SessionDep, cfg: ConfigDep
) -> dict[str, Any]:
    row, issue, created = service.record(
        session,
        asset_id,
        service.RecordInput(**body.model_dump()),
        cfg,
    )
    out = service.as_dict(row)
    out["issue_created"] = created
    HUB.publish(ISSUES, "maintenance_recorded", out)
    if issue is not None and created:
        HUB.publish(ISSUES, "issue_created", issue_service.summary(issue))
    return out


class MaintenanceUpdate(BaseModel):
    """Fields to correct; anything left out stays as it is."""

    technician: str | None = Field(default=None, min_length=1, max_length=64)
    condition: Literal["GOOD", "FAIR", "POOR"] | None = None
    action_taken: (
        Literal["INSPECTED", "CLEANED", "ADJUSTED", "REPAIRED", "REPLACED_PART"] | None
    ) = None
    notes: str | None = Field(default=None, max_length=2000)
    vibration_mm_s: float | None = Field(default=None, ge=0, le=100)
    temp_c: float | None = Field(default=None, ge=-20, le=150)
    current_a: float | None = Field(default=None, ge=0, le=5000)


@router.patch("/api/maintenance/{record_id}", dependencies=[Depends(maintenance_rate_limit)])
def update_record(
    record_id: int, body: MaintenanceUpdate, session: SessionDep, cfg: ConfigDep
) -> dict[str, Any]:
    """Correct a saved inspection. A measurement sent as null is cleared."""
    changes = body.model_dump(exclude_unset=True)
    for required in ("technician", "condition", "action_taken"):
        if changes.get(required, "") is None:
            changes.pop(required)  # these cannot be cleared, only changed
    if "notes" in changes and changes["notes"] is None:
        changes["notes"] = ""
    row = service.update(session, record_id, changes, cfg)
    out = service.as_dict(row)
    HUB.publish(ISSUES, "maintenance_recorded", out)
    return out


@router.delete(
    "/api/maintenance/{record_id}",
    status_code=200,
    dependencies=[Depends(maintenance_rate_limit)],
)
def delete_record(record_id: int, session: SessionDep) -> dict[str, Any]:
    """Remove a wrong inspection entry."""
    row = service.delete(session, record_id)
    out = {"id": record_id, "asset_id": row.asset_id, "deleted": True}
    HUB.publish(ISSUES, "maintenance_recorded", out)
    return out


@router.get("/api/assets/{asset_id}/maintenance")
def list_for_asset(
    asset_id: str,
    session: SessionDep,
    cfg: ConfigDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    if ops.ensure_asset(session, asset_id, cfg) is None:
        raise ApiError(404, "asset_not_found", f"asset {asset_id!r} is not configured")
    rows = service.history(session, asset_id, limit)
    return {
        "asset_id": asset_id,
        "records": [service.as_dict(row) for row in reversed(rows)],
        "count": len(rows),
    }


@router.get("/api/maintenance")
def list_recent(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    rows = service.recent(session, limit)
    return {"records": [service.as_dict(row) for row in rows], "count": len(rows)}


__all__ = ["maintenance_rate_limit", "router"]
