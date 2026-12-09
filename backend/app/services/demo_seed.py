"""Demo data for the technician phone (DEMO_MODE only).

Creates, from ``config/demo_technician.yaml``, a few open work orders and an
inspection history so the phone page has something to show before a scenario
has produced real work. Every issue made here carries ``demo_seed: true`` in
its evidence. The phone labels those work orders "Demo data", and the ledger
and the learning loop skip them, so demo jobs never inflate an estimate or
teach the trial anything.

Seeding twice does nothing the second time: an open demo work order on an
asset means that asset is already seeded.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import REPO_ROOT, AppConfig
from backend.app.errors import ApiError
from backend.app.events import HUB, ISSUES
from backend.app.models import Issue, MaintenanceRecord, ReadingSummaryModel, WorkOrder
from backend.app.ranking import RankInput, rank
from backend.app.repositories import ops
from backend.app.services import maintenance
from backend.app.services.issues import summary as issue_summary
from backend.app.services.work_orders import ACTIVE_STATES, WorkOrderService

SEED_PATH = REPO_ROOT / "config" / "demo_technician.yaml"
DEMO_FLAG = "demo_seed"


def is_demo_issue(issue: Issue | None) -> bool:
    """True for an issue created by this module."""
    return bool(issue is not None and (issue.evidence_json or {}).get(DEMO_FLAG))


def load_seed(path: Path = SEED_PATH) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ApiError(404, "demo_seed_missing", f"{path.name} is not present") from exc
    if not isinstance(data, dict):
        raise ApiError(500, "demo_seed_invalid", f"{path.name} is not a mapping")
    return data


def _open_demo_assets(session: Session) -> set[str]:
    rows = session.execute(
        select(Issue, WorkOrder)
        .join(WorkOrder, WorkOrder.issue_id == Issue.id)
        .where(WorkOrder.state.in_(ACTIVE_STATES))
    ).all()
    return {issue.asset_id for issue, _ in rows if is_demo_issue(issue)}


def _evidence(session: Session, asset_id: str) -> dict[str, Any]:
    """Demo flag, plus the window end in the readings' own (simulated) time.

    A trial on a demo job then reads the asset's latest readings instead of
    looking at wall-clock time, where the simulator has no data.
    """
    evidence: dict[str, Any] = {DEMO_FLAG: True, "note": "Demo data for the technician phone"}
    latest = session.scalars(
        select(ReadingSummaryModel.ts)
        .where(ReadingSummaryModel.asset_id == asset_id)
        .order_by(ReadingSummaryModel.ts.desc())
        .limit(1)
    ).first()
    if latest is not None:
        aware = latest if latest.tzinfo is not None else latest.replace(tzinfo=UTC)
        evidence["window_end"] = aware.isoformat()
    return evidence


def _demo_issue(session: Session, cfg: AppConfig, job: dict[str, Any]) -> Issue:
    asset_id = str(job["asset"])
    asset = ops.asset_cfg(cfg, asset_id)
    spd_id = getattr(asset, "spd_id", None)
    ranked = rank(
        RankInput(
            excess_kw=0.0,
            trend_kw_per_day=0.0,
            rated_kw=float(getattr(asset, "rated_kw", 0.0) or 0.0),
            criticality=float(getattr(asset, "criticality", 0.0) or 0.0),
            spd_consumed_pct=ops.spd_consumed_pct(session, spd_id),
        ),
        cfg,
    )
    risk = max(ranked.failure_risk, float(job.get("failure_risk", 0.0)))
    weight = cfg.ranking.weights.get("failure_risk", 0.0)
    issue = Issue(
        asset_id=asset_id,
        kind=str(job.get("kind", "INSPECTION")),
        status="WORK_ORDER",
        failure_risk=risk,
        tenant_impact=ranked.tenant_impact,
        energy_waste=0.0,
        score=min(1.0, ranked.score + weight * (risk - ranked.failure_risk)),
        excess_kw=0.0,
        review_flag=False,
        evidence_json=_evidence(session, asset_id),
    )
    session.add(issue)
    session.commit()
    session.refresh(issue)
    return issue


def seed(session: Session, cfg: AppConfig, now: datetime | None = None) -> dict[str, Any]:
    """Create the demo work orders and inspections that are not there yet."""
    data = load_seed()
    technician = str(data.get("technician") or "Demo technician")
    now = now or datetime.now(UTC)
    already = _open_demo_assets(session)
    created_orders: list[int] = []

    for job in data.get("work_orders") or []:
        asset_id = str(job["asset"])
        if asset_id in already or ops.ensure_asset(session, asset_id, cfg) is None:
            continue
        issue = _demo_issue(session, cfg, job)
        HUB.publish(ISSUES, "issue_created", issue_summary(issue))
        order = WorkOrderService(session, cfg).create(
            issue.id, job.get("summary_en"), job.get("summary_ms")
        )
        created_orders.append(order.id)

    created_records = 0
    seeded_assets = {
        row.asset_id
        for row in session.scalars(
            select(MaintenanceRecord).where(MaintenanceRecord.technician == technician)
        )
    }
    for entry in data.get("inspections") or []:
        asset_id = str(entry["asset"])
        if asset_id in seeded_assets:
            continue  # this asset's demo history is already there
        maintenance.record(
            session,
            asset_id,
            maintenance.RecordInput(
                technician=technician,
                condition=str(entry.get("condition", "GOOD")),
                action_taken=str(entry.get("action_taken", "INSPECTED")),
                notes=f"[Demo] {entry.get('notes', '')}".strip(),
                vibration_mm_s=entry.get("vibration_mm_s"),
                temp_c=entry.get("temp_c"),
                current_a=entry.get("current_a"),
                recorded_at=now - timedelta(days=float(entry.get("days_ago", 0))),
            ),
            cfg,
        )
        created_records += 1
    session.commit()
    return {
        "work_orders_created": created_orders,
        "inspections_created": created_records,
        "already_seeded": sorted(already),
        "demo": True,
    }


__all__ = ["DEMO_FLAG", "SEED_PATH", "is_demo_issue", "load_seed", "seed"]
