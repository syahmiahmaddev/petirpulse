"""Request bodies for the core API (TR-INT-01: validate every request body)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.app.work_orders import WorkOrderState


class WorkOrderCreate(BaseModel):
    issue_id: int = Field(gt=0, description="The issue the work order addresses.")
    summary_en: str | None = Field(default=None, max_length=2000)
    summary_ms: str | None = Field(default=None, max_length=2000)


class WorkOrderPatch(BaseModel):
    state: WorkOrderState = Field(description="The state to move the work order to.")
    note: str | None = Field(default=None, max_length=2000)


class OverrideRequest(BaseModel):
    action: Literal["approve", "reject", "override"]
    reason: str = Field(min_length=1, max_length=2000, description="Required. Why this decision.")
    new_cause: str | None = Field(
        default=None, max_length=64, description="Required for an override: the corrected cause."
    )


class FeedbackRequest(BaseModel):
    confirmed_cause: str = Field(min_length=1, max_length=64)
    notes: str = Field(default="", max_length=4000)
    false_alarm: bool = False


class EmptyRequest(BaseModel):
    """For endpoints that take no body."""


__all__ = [
    "EmptyRequest",
    "FeedbackRequest",
    "OverrideRequest",
    "WorkOrderCreate",
    "WorkOrderPatch",
]
