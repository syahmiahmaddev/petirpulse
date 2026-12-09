"""Read-only queries that feed the SIDANG MESIN evidence packet (TR-DAT-05).

Only operational tables are read here. Ground truth is a separate store and is
never imported or queried from this module (TR-ARC-05, FR-SIM-09).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import (
    Asset,
    DoseState,
    Issue,
    ReadingSummaryModel,
    Sensor,
    SurgeEventModel,
    Trial,
    WorkOrder,
)


class EvidenceRepository:
    """Repository seam so trial logic stays independent of SQLite details."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_asset(self, asset_id: str) -> Asset | None:
        return self.session.get(Asset, asset_id)

    def readings(self, asset_id: str, start: datetime, end: datetime) -> list[ReadingSummaryModel]:
        stmt = (
            select(ReadingSummaryModel)
            .where(
                ReadingSummaryModel.asset_id == asset_id,
                ReadingSummaryModel.ts >= start,
                ReadingSummaryModel.ts <= end,
            )
            .order_by(ReadingSummaryModel.ts.asc())
        )
        return list(self.session.scalars(stmt))

    def surge_events(self, asset_id: str, since: datetime) -> list[SurgeEventModel]:
        stmt = (
            select(SurgeEventModel)
            .where(
                SurgeEventModel.asset_id == asset_id,
                SurgeEventModel.ts >= since,
            )
            .order_by(SurgeEventModel.ts.desc())
        )
        return list(self.session.scalars(stmt))

    def dose_state(self, asset_id: str) -> DoseState | None:
        return self.session.get(DoseState, asset_id)

    def sensors(self, asset_id: str) -> list[Sensor]:
        stmt = select(Sensor).where(Sensor.asset_id == asset_id).order_by(Sensor.id.asc())
        return list(self.session.scalars(stmt))

    def work_orders(self, asset_id: str) -> list[WorkOrder]:
        stmt = (
            select(WorkOrder)
            .join(Issue, WorkOrder.issue_id == Issue.id)
            .where(Issue.asset_id == asset_id)
            .order_by(WorkOrder.created_at.desc())
        )
        return list(self.session.scalars(stmt))

    def earlier_trials(self, asset_id: str, exclude_trial_id: int | None = None) -> list[Trial]:
        stmt = (
            select(Trial)
            .join(Issue, Trial.issue_id == Issue.id)
            .where(Issue.asset_id == asset_id)
            .order_by(Trial.started_at.desc())
        )
        if exclude_trial_id is not None:
            stmt = stmt.where(Trial.id != exclude_trial_id)
        return list(self.session.scalars(stmt))
