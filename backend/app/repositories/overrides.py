"""Override repository (TR-DAT-05, FR-WO-05).

An operator may approve, reject or override a verdict with a required reason.
Overrides are stored and counted for the override-rate metric (FR-WO-06).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Override

ALLOWED_ACTIONS = ("APPROVE", "REJECT", "OVERRIDE")


class OverrideRepository:
    """Persistence for operator verdict overrides."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        issue_id: int,
        action: str,
        reason: str,
        trial_id: int | None = None,
        new_cause: str | None = None,
    ) -> Override:
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"action must be one of {ALLOWED_ACTIONS}")
        if not reason.strip():
            raise ValueError("reason is required")
        record = Override(
            issue_id=issue_id,
            trial_id=trial_id,
            action=action,
            new_cause=new_cause,
            reason=reason,
            ts=datetime.now(UTC),
        )
        self.session.add(record)
        self.session.commit()
        self.session.refresh(record)
        return record

    def list_for_issue(self, issue_id: int) -> list[Override]:
        stmt = select(Override).where(Override.issue_id == issue_id).order_by(Override.ts.desc())
        return list(self.session.scalars(stmt))
