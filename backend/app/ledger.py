"""Sustainability ledger calculations and persistence (FR-SUS-01..08, TR-SUS-01..04, TDD 4.8).

Every metric produced here is explicitly labelled ``estimate`` and paired with
its formula and inputs in ``assumptions_json``. When the configured grid
emission factor is ``None``, CO2e avoided is never computed or guessed
(TR-SUS-03).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.models import (
    ByteCounterModel,
    Feedback,
    Issue,
    LedgerEntry,
    Trial,
    WorkOrder,
)

# Default assumption when an issue has no projected time_left range yet (hours).
DEFAULT_HOURS_UNREPAIRED = 14.0 * 24.0
DEFAULT_HOURS_EARLY_REPAIR = 24.0
REPAIR_KEYWORDS = ("spd", "controller", "board", "bearing", "repair", "repaired")
REPAIR_CAUSES = {"LIGHTNING_DAMAGE", "NORMAL_WEAR_FOULING"}
CALLOUT_AVOIDED_CAUSES = {"SENSOR_FAULT", "NORMAL_LOAD"}


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def compute_energy_saved_kwh(
    excess_kw: float,
    hours_unrepaired_without_flag: float,
    hours_until_early_repair: float,
) -> float:
    """FR-SUS-01: energy_saved_kwh = excess_kw * hours_unrepaired - excess_kw * hours_early."""
    if excess_kw <= 0.0:
        return 0.0
    saved = excess_kw * hours_unrepaired_without_flag - excess_kw * hours_until_early_repair
    return round(max(0.0, saved), 3)


def compute_co2e_avoided_kg(
    energy_saved_kwh: float,
    grid_emission_factor_kg_per_kwh: float | None,
) -> float | None:
    """FR-SUS-02 / TR-SUS-03: return None when emission factor is not configured."""
    if grid_emission_factor_kg_per_kwh is None:
        return None
    return round(max(0.0, energy_saved_kwh * grid_emission_factor_kg_per_kwh), 3)


def compute_lead_time_gained_days(
    flag_date: datetime,
    projected_failure_date: datetime,
) -> float:
    """FR-SUS-06: lead_time_gained_days = projected_failure_date - flag_date."""
    start = _aware(flag_date)
    end = _aware(projected_failure_date)
    assert start is not None and end is not None
    days = (end - start).total_seconds() / 86400.0
    return round(max(0.0, days), 2)


def _estimate_hours_for_issue(issue: Issue, order: WorkOrder) -> tuple[float, float, float | None]:
    """Return (hours_unrepaired_without_flag, hours_until_early_repair, lead_time_days)."""
    lead_days: float | None = None
    if issue.time_left_low is not None and issue.time_left_high is not None:
        lead_days = round((issue.time_left_low + issue.time_left_high) / 2.0, 2)
    elif issue.time_left_low is not None:
        lead_days = round(issue.time_left_low, 2)
    elif issue.time_left_high is not None:
        lead_days = round(issue.time_left_high, 2)

    hours_unrepaired = (
        max(0.0, lead_days * 24.0) if lead_days is not None else DEFAULT_HOURS_UNREPAIRED
    )

    created = _aware(order.created_at)
    fixed = _aware(order.fixed_at)
    if created is not None and fixed is not None and fixed >= created:
        hours_early = round((fixed - created).total_seconds() / 3600.0, 3)
        # Keep early repair bounded by hours_unrepaired so simulated vs wall clock mismatch
        # cannot produce negative savings when the repair happened promptly.
        if hours_early > hours_unrepaired:
            hours_early = min(DEFAULT_HOURS_EARLY_REPAIR, hours_unrepaired * 0.25)
    else:
        hours_early = min(DEFAULT_HOURS_EARLY_REPAIR, hours_unrepaired * 0.25)

    return hours_unrepaired, hours_early, lead_days


def record_work_order_fixed_entries(
    session: Session,
    order: WorkOrder,
    cfg: AppConfig,
) -> list[LedgerEntry]:
    """Create estimate ledger entries when a work order reaches FIXED (AT-10, FR-SUS-01..06)."""
    existing = session.scalars(
        select(LedgerEntry).where(LedgerEntry.work_order_id == order.id).limit(1)
    ).first()
    if existing is not None:
        return []

    issue = session.get(Issue, order.issue_id)
    if issue is None or (issue.evidence_json or {}).get("demo_seed"):
        return []  # demo jobs never count towards an estimate

    hours_unrepaired, hours_early, lead_days = _estimate_hours_for_issue(issue, order)
    excess_kw = float(issue.excess_kw or 0.0)
    energy_kwh = compute_energy_saved_kwh(excess_kw, hours_unrepaired, hours_early)

    entries: list[LedgerEntry] = [
        LedgerEntry(
            work_order_id=order.id,
            metric="energy_saved_kwh",
            value=energy_kwh,
            unit="kWh",
            assumptions_json={
                "label": "estimate",
                "formula": "excess_kw * hours_unrepaired_without_flag - excess_kw * hours_until_early_repair",
                "excess_kw": excess_kw,
                "hours_unrepaired_without_flag": round(hours_unrepaired, 2),
                "hours_until_early_repair": round(hours_early, 2),
                "undetected_failure_assumption": cfg.ledger.undetected_failure_assumption,
            },
        )
    ]

    factor = cfg.ledger.grid_emission_factor_kg_per_kwh
    co2e = compute_co2e_avoided_kg(energy_kwh, factor)
    if co2e is not None:
        entries.append(
            LedgerEntry(
                work_order_id=order.id,
                metric="co2e_avoided_kg",
                value=co2e,
                unit="kg CO2e",
                assumptions_json={
                    "label": "estimate",
                    "formula": "energy_saved_kwh * grid_emission_factor_kg_per_kwh",
                    "energy_saved_kwh": energy_kwh,
                    "grid_emission_factor_kg_per_kwh": factor,
                    "source": cfg.ledger.emission_factor_source,
                    "year": cfg.ledger.emission_factor_year,
                },
            )
        )

    if lead_days is not None:
        entries.append(
            LedgerEntry(
                work_order_id=order.id,
                metric="lead_time_gained_days",
                value=lead_days,
                unit="days",
                assumptions_json={
                    "label": "estimate",
                    "formula": "projected_failure_date - flag_date",
                    "time_left_low": issue.time_left_low,
                    "time_left_high": issue.time_left_high,
                },
            )
        )

    for entry in entries:
        session.add(entry)
    session.flush()
    return entries


def _is_demo_order(session: Session, work_order_id: int) -> bool:
    order = session.get(WorkOrder, work_order_id)
    issue = session.get(Issue, order.issue_id) if order is not None else None
    return bool(issue is not None and (issue.evidence_json or {}).get("demo_seed"))


def _count_parts_repaired(session: Session) -> int:
    """Count technician-confirmed part repairs (SPD, controller board, bearing)."""
    count = 0
    for fb in session.scalars(select(Feedback)):
        if fb.false_alarm or _is_demo_order(session, fb.work_order_id):
            continue
        notes_lower = (fb.notes or "").lower()
        cause = (fb.confirmed_cause or "").upper()
        if cause in REPAIR_CAUSES or any(kw in notes_lower for kw in REPAIR_KEYWORDS):
            count += 1
    return count


def _count_callouts_avoided(session: Session) -> int:
    """Count SENSOR_FAULT and NORMAL_LOAD verdicts that did not create a work order."""
    issues_with_wo = set(session.scalars(select(WorkOrder.issue_id)).all())
    count = 0
    for trial in session.scalars(select(Trial)):
        if trial.issue_id in issues_with_wo:
            continue
        verdict = trial.verdict_json or {}
        cause = str(verdict.get("cause") or "").upper()
        if cause in CALLOUT_AVOIDED_CAUSES:
            count += 1
    return count


def _latest_data_not_sent(session: Session) -> tuple[int, int, int]:
    """Return (data_not_sent_bytes, raw_bytes, summary_bytes) from latest byte counter."""
    latest: ByteCounterModel | None = session.scalars(
        select(ByteCounterModel).order_by(desc(ByteCounterModel.id)).limit(1)
    ).first()
    if latest is None:
        return 0, 0, 0
    saved = max(0, int(latest.raw_bytes) - int(latest.summary_bytes))
    return saved, int(latest.raw_bytes), int(latest.summary_bytes)


def build_ledger_summary(session: Session, cfg: AppConfig) -> dict[str, Any]:
    """Assemble all six sustainability ledger metrics with assumptions (FR-SUS-01..08)."""
    all_entries = list(session.scalars(select(LedgerEntry)).all())

    energy_entries = [e for e in all_entries if e.metric == "energy_saved_kwh"]
    energy_saved = round(sum(float(e.value) for e in energy_entries), 3)

    lead_entries = [e for e in all_entries if e.metric == "lead_time_gained_days"]
    lead_time_days = round(sum(float(e.value) for e in lead_entries), 2)

    factor = cfg.ledger.grid_emission_factor_kg_per_kwh
    co2e_avoided = compute_co2e_avoided_kg(energy_saved, factor)

    parts_repaired = _count_parts_repaired(session)
    callouts_avoided = _count_callouts_avoided(session)
    data_not_sent, raw_bytes, summary_bytes = _latest_data_not_sent(session)

    emission_info = {
        "kg_per_kwh": factor,
        "source": cfg.ledger.emission_factor_source,
        "year": cfg.ledger.emission_factor_year,
        "configured": factor is not None,
        "message": None if factor is not None else "emission factor not configured",
    }

    metrics: list[dict[str, Any]] = [
        {
            "metric": "energy_saved_kwh",
            "title": "Energy saved",
            "value": energy_saved,
            "unit": "kWh",
            "label": "estimate",
            "available": True,
            "message": None,
            "assumptions": {
                "formula": "excess_kw * hours_unrepaired_without_flag - excess_kw * hours_until_early_repair",
                "undetected_failure_assumption": cfg.ledger.undetected_failure_assumption,
                "work_orders_counted": len(energy_entries),
                "entries": [e.assumptions_json for e in energy_entries[-5:]],
            },
        },
        {
            "metric": "co2e_avoided_kg",
            "title": "CO2e avoided",
            "value": co2e_avoided,
            "unit": "kg CO2e",
            "label": "estimate",
            "available": factor is not None,
            "message": None if factor is not None else "emission factor not configured",
            "assumptions": {
                "formula": "energy_saved_kwh * grid_emission_factor_kg_per_kwh",
                "energy_saved_kwh": energy_saved,
                "grid_emission_factor_kg_per_kwh": factor,
                "source": cfg.ledger.emission_factor_source,
                "year": cfg.ledger.emission_factor_year,
            },
        },
        {
            "metric": "parts_repaired_instead_of_replaced",
            "title": "Parts repaired instead of replaced",
            "value": parts_repaired,
            "unit": "parts",
            "label": "estimate",
            "available": True,
            "message": None,
            "assumptions": {
                "formula": "count(technician-confirmed part repairs: SPD, controller board, bearing)",
                "confirmed_feedback_count": parts_repaired,
            },
        },
        {
            "metric": "callouts_avoided",
            "title": "Unnecessary callouts avoided",
            "value": callouts_avoided,
            "unit": "callouts",
            "label": "estimate",
            "available": True,
            "message": None,
            "assumptions": {
                "formula": "count(SENSOR_FAULT and NORMAL_LOAD verdicts without a work order)",
                "callouts_avoided": callouts_avoided,
            },
        },
        {
            "metric": "data_not_sent_bytes",
            "title": "Upstream data not sent",
            "value": data_not_sent,
            "unit": "bytes",
            "label": "estimate",
            "available": True,
            "message": None,
            "assumptions": {
                "formula": "raw_bytes - summary_bytes (measured edge/cloud split)",
                "raw_bytes": raw_bytes,
                "summary_bytes": summary_bytes,
            },
        },
        {
            "metric": "lead_time_gained_days",
            "title": "Lead time gained",
            "value": lead_time_days,
            "unit": "days",
            "label": "estimate",
            "available": True,
            "message": None,
            "assumptions": {
                "formula": "projected_failure_date - flag_date",
                "work_orders_counted": len(lead_entries),
            },
        },
    ]

    return {
        "available": True,
        "reason": None,
        "label": "estimate",
        "metrics": metrics,
        "emission_factor": emission_info,
    }


__all__ = [
    "build_ledger_summary",
    "compute_co2e_avoided_kg",
    "compute_energy_saved_kwh",
    "compute_lead_time_gained_days",
    "record_work_order_fixed_entries",
]
