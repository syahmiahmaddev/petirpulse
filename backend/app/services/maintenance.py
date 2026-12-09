"""Technician inspection records (maintenance history).

A technician on site logs what they measured (vibration, temperature, current),
the condition they saw and what they did. Each new record is compared with the
asset's earlier records the moment it is saved:

- with ``maintenance.min_history_for_z`` or more earlier values, a value whose
  z-score against them reaches ``maintenance.z_threshold`` is flagged;
- with fewer, a change of ``maintenance.pct_change_threshold`` percent or more
  against the most recent earlier value is flagged;
- a condition worse than last time, or a POOR condition, is flagged too.

The comparison is stored on the record, so history shows what was flagged then.
An anomalous record on an asset with no open issue raises an INSPECTION issue,
so SIDANG MESIN can try it; the trial's evidence packet carries the latest
records either way (see ``trial/packet.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import fmean, pstdev
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, MaintenanceConfig
from backend.app.errors import ApiError
from backend.app.models import Issue, MaintenanceRecord, WorkOrder
from backend.app.ranking import RankInput, rank
from backend.app.repositories import ops

FIELDS: tuple[str, ...] = ("vibration_mm_s", "temp_c", "current_a")
CONDITIONS: tuple[str, ...] = ("GOOD", "FAIR", "POOR")
ACTIONS: tuple[str, ...] = ("INSPECTED", "CLEANED", "ADJUSTED", "REPAIRED", "REPLACED_PART")
INSPECTION_KIND = "INSPECTION"

_CONDITION_RANK = {name: index for index, name in enumerate(CONDITIONS)}


@dataclass(frozen=True)
class RecordInput:
    technician: str
    condition: str
    action_taken: str
    notes: str = ""
    vibration_mm_s: float | None = None
    temp_c: float | None = None
    current_a: float | None = None
    work_order_id: int | None = None
    recorded_at: datetime | None = None


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def _compare_field(value: float, history: list[float], cfg: MaintenanceConfig) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "value": value,
        "history": len(history),
        "method": "first",
        "mean": None,
        "std": None,
        "z": None,
        "previous": history[-1] if history else None,
        "pct_change": None,
        "flagged": False,
    }
    if not history:
        return entry
    if len(history) >= cfg.min_history_for_z:
        mean = fmean(history)
        std = pstdev(history)
        entry.update(method="z_score", mean=round(mean, 3), std=round(std, 3))
        if std > 0:
            z = (value - mean) / std
            entry["z"] = round(z, 2)
            entry["flagged"] = abs(z) >= cfg.z_threshold
            return entry
        # Every earlier value was identical: a z-score is undefined, so fall
        # back to the percentage change against that value.
        reference = mean
    else:
        entry["method"] = "pct_change"
        reference = history[-1]
    if reference != 0:
        pct = (value - reference) / abs(reference) * 100.0
        entry["pct_change"] = round(pct, 1)
        entry["flagged"] = abs(pct) >= cfg.pct_change_threshold
    return entry


def compare(
    previous: list[MaintenanceRecord],
    values: dict[str, float | None],
    condition: str,
    cfg: MaintenanceConfig,
) -> dict[str, Any]:
    """Compare one new record with the asset's earlier records (oldest first)."""
    findings: dict[str, dict[str, Any]] = {}
    for field in FIELDS:
        value = values.get(field)
        if value is None:
            continue
        history = [getattr(r, field) for r in previous if getattr(r, field) is not None]
        findings[field] = _compare_field(float(value), [float(v) for v in history], cfg)

    previous_condition = previous[-1].condition if previous else None
    worsened = (
        previous_condition is not None
        and _CONDITION_RANK[condition] > _CONDITION_RANK[previous_condition]
    )
    flagged = [name for name, entry in findings.items() if entry["flagged"]]
    if not previous:
        status = "FIRST_RECORD"
    elif flagged or worsened or condition == "POOR":
        status = "ANOMALOUS"
    else:
        status = "NORMAL"

    # 0..1 severity for ranking an INSPECTION issue: how far past the threshold
    # the worst value went (twice the threshold or more counts as 1).
    severity = 0.0
    for entry in findings.values():
        if entry["z"] is not None:
            severity = max(severity, abs(entry["z"]) / (2 * cfg.z_threshold))
        if entry["pct_change"] is not None:
            severity = max(severity, abs(entry["pct_change"]) / (2 * cfg.pct_change_threshold))
    if condition == "POOR":
        severity = max(severity, 0.5)
    return {
        "status": status,
        "flagged_fields": flagged,
        "previous_condition": previous_condition,
        "condition_worsened": worsened,
        "severity": round(min(severity, 1.0), 3),
        "findings": findings,
        "records_compared": len(previous),
        "thresholds": {
            "z": cfg.z_threshold,
            "pct_change": cfg.pct_change_threshold,
            "min_history_for_z": cfg.min_history_for_z,
        },
    }


def history(session: Session, asset_id: str, limit: int | None = None) -> list[MaintenanceRecord]:
    """The asset's records, oldest first (the last ``limit`` when given)."""
    rows = list(
        session.scalars(
            select(MaintenanceRecord)
            .where(MaintenanceRecord.asset_id == asset_id)
            .order_by(MaintenanceRecord.recorded_at, MaintenanceRecord.id)
        )
    )
    return rows[-limit:] if limit else rows


def recent(session: Session, limit: int) -> list[MaintenanceRecord]:
    """The newest records across every asset, newest first."""
    return list(
        session.scalars(
            select(MaintenanceRecord)
            .order_by(MaintenanceRecord.recorded_at.desc(), MaintenanceRecord.id.desc())
            .limit(limit)
        )
    )


def as_dict(record: MaintenanceRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "asset_id": record.asset_id,
        "work_order_id": record.work_order_id,
        "issue_id": record.issue_id,
        "technician": record.technician,
        "vibration_mm_s": record.vibration_mm_s,
        "temp_c": record.temp_c,
        "current_a": record.current_a,
        "condition": record.condition,
        "action_taken": record.action_taken,
        "notes": record.notes,
        "comparison": record.comparison_json,
        "recorded_at": _iso(record.recorded_at),
    }


def _active_issue(session: Session, asset_id: str) -> Issue | None:
    return session.scalars(
        select(Issue)
        .where(Issue.asset_id == asset_id, Issue.status.not_in(ops.ISSUE_CLOSED_STATUSES))
        .order_by(Issue.score.desc(), Issue.id)
        .limit(1)
    ).first()


def _raise_issue(
    session: Session, record: MaintenanceRecord, comparison: dict[str, Any], cfg: AppConfig
) -> Issue:
    asset = ops.asset_cfg(cfg, record.asset_id)
    rated_kw = float(getattr(asset, "rated_kw", 0.0) or 0.0)
    criticality = float(getattr(asset, "criticality", 0.0) or 0.0)
    spd_id = getattr(asset, "spd_id", None)
    result = rank(
        RankInput(
            excess_kw=0.0,
            trend_kw_per_day=0.0,
            rated_kw=rated_kw,
            criticality=criticality,
            spd_consumed_pct=ops.spd_consumed_pct(session, spd_id),
        ),
        cfg,
    )
    # The inspection's severity stands in for the residual term: the issue is
    # ranked by what the technician measured, with the usual weights.
    risk = max(result.failure_risk, float(comparison["severity"]))
    weight = cfg.ranking.weights.get("failure_risk", 0.0)
    issue = Issue(
        asset_id=record.asset_id,
        kind=INSPECTION_KIND,
        status="AWAITING_TRIAL",
        failure_risk=risk,
        tenant_impact=result.tenant_impact,
        energy_waste=result.energy_waste,
        score=min(1.0, result.score + weight * (risk - result.failure_risk)),
        excess_kw=0.0,
        review_flag=False,
        evidence_json={
            "source": "inspection",
            "maintenance_record_id": record.id,
            "comparison": comparison,
        },
    )
    session.add(issue)
    session.flush()
    return issue


def record(
    session: Session, asset_id: str, payload: RecordInput, cfg: AppConfig
) -> tuple[MaintenanceRecord, Issue | None, bool]:
    """Save one inspection; returns ``(record, linked_issue, issue_created)``."""
    if ops.ensure_asset(session, asset_id, cfg) is None:
        raise ApiError(404, "asset_not_found", f"asset {asset_id!r} is not configured")
    if payload.condition not in CONDITIONS:
        raise ApiError(422, "invalid_condition", f"condition must be one of {list(CONDITIONS)}")
    if payload.action_taken not in ACTIONS:
        raise ApiError(422, "invalid_action", f"action_taken must be one of {list(ACTIONS)}")
    values = {field: getattr(payload, field) for field in FIELDS}
    if all(value is None for value in values.values()) and not payload.notes.strip():
        raise ApiError(
            422, "empty_record", "give at least one measurement or a note", {"fields": FIELDS}
        )
    if payload.work_order_id is not None:
        order = session.get(WorkOrder, payload.work_order_id)
        issue_of_order = session.get(Issue, order.issue_id) if order else None
        if order is None or issue_of_order is None or issue_of_order.asset_id != asset_id:
            raise ApiError(
                422,
                "work_order_mismatch",
                f"work order {payload.work_order_id} does not belong to {asset_id}",
            )

    previous = history(session, asset_id)
    comparison = compare(previous, values, payload.condition, cfg.maintenance)
    row = MaintenanceRecord(
        asset_id=asset_id,
        work_order_id=payload.work_order_id,
        technician=payload.technician.strip()[:64] or "technician",
        condition=payload.condition,
        action_taken=payload.action_taken,
        notes=payload.notes.strip(),
        comparison_json=comparison,
        recorded_at=payload.recorded_at or datetime.now(UTC),
        **values,
    )
    session.add(row)
    session.flush()

    issue = _active_issue(session, asset_id)
    created = False
    if (
        issue is None
        and comparison["status"] == "ANOMALOUS"
        and cfg.maintenance.raise_issue_on_anomaly
    ):
        issue = _raise_issue(session, row, comparison, cfg)
        created = True
    if issue is not None:
        row.issue_id = issue.id
    session.commit()
    return row, issue, created


def update(
    session: Session, record_id: int, changes: dict[str, Any], cfg: AppConfig
) -> MaintenanceRecord:
    """Correct a saved inspection and compare it again with the records before it.

    Only the record changes: an issue it raised earlier stays, because that
    issue may already have been tried. The comparison is redone against the
    asset's earlier records so the stored verdict matches the corrected values.
    """
    row = session.get(MaintenanceRecord, record_id)
    if row is None:
        raise ApiError(404, "record_not_found", f"inspection {record_id} does not exist")
    if "condition" in changes and changes["condition"] not in CONDITIONS:
        raise ApiError(422, "invalid_condition", f"condition must be one of {list(CONDITIONS)}")
    if "action_taken" in changes and changes["action_taken"] not in ACTIONS:
        raise ApiError(422, "invalid_action", f"action_taken must be one of {list(ACTIONS)}")
    for name, value in changes.items():
        setattr(row, name, value)
    values = {field: getattr(row, field) for field in FIELDS}
    if all(value is None for value in values.values()) and not (row.notes or "").strip():
        raise ApiError(422, "empty_record", "a record needs at least one value or a note")
    earlier = [
        other
        for other in history(session, row.asset_id)
        if other.id != row.id and _aware(other.recorded_at) < _aware(row.recorded_at)
    ]
    row.comparison_json = compare(earlier, values, row.condition, cfg.maintenance)
    session.commit()
    session.refresh(row)
    return row


def delete(session: Session, record_id: int) -> MaintenanceRecord:
    """Remove a saved inspection (a wrong entry). Returns the removed row."""
    row = session.get(MaintenanceRecord, record_id)
    if row is None:
        raise ApiError(404, "record_not_found", f"inspection {record_id} does not exist")
    session.delete(row)
    session.commit()
    return row


__all__ = [
    "ACTIONS",
    "CONDITIONS",
    "FIELDS",
    "INSPECTION_KIND",
    "RecordInput",
    "as_dict",
    "compare",
    "delete",
    "history",
    "recent",
    "record",
    "update",
]
