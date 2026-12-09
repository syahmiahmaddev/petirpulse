"""Persistence for SIDANG MESIN trials (TR-DAT-05, TR-OBS-02).

The orchestrator passes already-validated data; this repository only owns the
transaction. Ground truth is never stored here (TR-ARC-05).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Trial


class TrialRepository:
    """Create and read trial rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        issue_id: int,
        packet_json: dict[str, Any],
        disposition: str,
        review_flag: bool,
        cached: bool,
        mock: bool,
        model: str,
        prompt_version: str,
        tokens_in: int,
        tokens_out: int,
        started_at: datetime,
        finished_at: datetime,
        timings_json: dict[str, Any],
        prosecutor_json: dict[str, Any] | None = None,
        defence_json: dict[str, Any] | None = None,
        witness_json: dict[str, Any] | None = None,
        verdict_json: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> Trial:
        trial = Trial(
            issue_id=issue_id,
            packet_json=packet_json,
            prosecutor_json=prosecutor_json,
            defence_json=defence_json,
            witness_json=witness_json,
            verdict_json=verdict_json,
            disposition=disposition,
            review_flag=review_flag,
            cached=cached,
            mock=mock,
            model=model,
            prompt_version=prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            timings_json=timings_json,
            started_at=started_at,
            finished_at=finished_at,
            error=error,
        )
        self.session.add(trial)
        self.session.commit()
        self.session.refresh(trial)
        return trial

    def latest_for_issue(self, issue_id: int) -> Trial | None:
        stmt = (
            select(Trial)
            .where(Trial.issue_id == issue_id)
            .order_by(Trial.started_at.desc(), Trial.id.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def list_for_issue(self, issue_id: int) -> list[Trial]:
        stmt = select(Trial).where(Trial.issue_id == issue_id).order_by(Trial.id.asc())
        return list(self.session.scalars(stmt))
