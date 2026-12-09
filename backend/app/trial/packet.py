"""Evidence packet builder (TDD 5.1, FR-TR-02, FR-TR-13, TR-SEC-08).

Every item gets an id (E1, E2, ...) so agents can cite it. The packet contains
only operational data: no ground truth, no scenario names, no tenant names and
no personal data. The ``references`` section is populated by the learning loop
(FR-LRN-02) from technician-confirmed cases.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import pstdev
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.learning import reference_cases_for_packet
from backend.app.models import Issue
from backend.app.repositories.evidence import EvidenceRepository
from backend.app.services.maintenance import history as maintenance_history

# Newest reading summaries copied into the packet, so agents see raw values too.
LATEST_READINGS = 4
# Most recent surge events listed one by one; the totals cover every event.
PACKET_SURGE_EVENTS = 8


class EvidenceItem(BaseModel):
    """One numbered, citable piece of evidence."""

    model_config = ConfigDict(extra="forbid")

    id: str
    section: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    # Where the item comes from, so an agent (and a reader) can tell measured
    # sensor data from what a technician reported or the system derived.
    source: str = "system"


class EvidencePacket(BaseModel):
    """The only data an agent sees besides its system prompt."""

    model_config = ConfigDict(extra="forbid")

    issue_id: int
    asset_id: str
    generated_at: datetime
    window_start: datetime
    window_end: datetime
    time_left_days: tuple[int, int] | None = None
    items: list[EvidenceItem]

    def item_ids(self) -> set[str]:
        return {item.id for item in self.items}

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _iso(value: datetime | None) -> str | None:
    return None if value is None else _aware(value).isoformat()


def _candidate_end(issue: Issue) -> datetime | None:
    """The end of the edge's candidate window, in the readings' own time.

    Readings are stamped with the source clock (the simulator's, in the demo),
    while ``issue.created_at`` is the core's wall clock. Ending the packet window
    at ``created_at`` would miss every reading whenever the two clocks differ,
    so the candidate's own window end is used when the edge sent one.
    """
    raw = (issue.evidence_json or {}).get("window_end")
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _time_left(issue: Issue) -> tuple[int, int] | None:
    if issue.time_left_low is None or issue.time_left_high is None:
        return None
    low = round(issue.time_left_low)
    high = round(issue.time_left_high)
    return (min(low, high), max(low, high))


def build_packet(
    issue: Issue,
    session: Session,
    cfg: AppConfig,
    now: datetime | None = None,
) -> EvidencePacket:
    """Build a deterministic evidence packet for one issue."""
    repo = EvidenceRepository(session)
    asset = repo.get_asset(issue.asset_id)
    if asset is None:
        raise ValueError(f"asset {issue.asset_id!r} does not exist")

    window_end = _aware(now or _candidate_end(issue) or issue.created_at or datetime.now(UTC))
    window_start = window_end - timedelta(days=cfg.chillersense.training_days)
    surge_since = window_end - timedelta(days=cfg.simulation.days)
    readings = repo.readings(issue.asset_id, window_start, window_end)
    surges = repo.surge_events(issue.asset_id, surge_since)
    dose = repo.dose_state(issue.asset_id)
    sensors = repo.sensors(issue.asset_id)
    work_orders = repo.work_orders(issue.asset_id)
    earlier_trials = repo.earlier_trials(issue.asset_id)

    residuals = [r.residual for r in readings if r.residual is not None]
    if len(residuals) > 1:
        residual_std: float | None = round(pstdev(residuals), 4)
    elif residuals:
        residual_std = 0.0
    else:
        residual_std = None
    residual_stats: dict[str, Any] = {
        "count": len(residuals),
        "mean": round(sum(residuals) / len(residuals), 4) if residuals else None,
        "std": residual_std,
        "min": round(min(residuals), 4) if residuals else None,
        "max": round(max(residuals), 4) if residuals else None,
    }
    daily: dict[str, list[float]] = {}
    for reading in readings:
        if reading.residual is None:
            continue
        daily.setdefault(_aware(reading.ts).date().isoformat(), []).append(reading.residual)
    daily_values = [
        {
            "date": day,
            "readings": len(values),
            "mean_residual": round(sum(values) / len(values), 4),
        }
        for day, values in sorted(daily.items())
    ]
    startup_readings = sum(1 for reading in readings if reading.startup_flag)
    startup_hours = startup_readings * cfg.simulation.interval_minutes / 60
    powers = [reading.power for reading in readings]
    time_left = _time_left(issue)

    items: list[EvidenceItem] = []

    def add(section: str, summary: str, data: dict[str, Any], source: str = "system") -> None:
        items.append(
            EvidenceItem(
                id=f"E{len(items) + 1}",
                section=section,
                summary=summary,
                data=data,
                source=source,
            )
        )

    add(
        "issue",
        f"Edge raised a {issue.kind} anomaly candidate for {issue.asset_id}.",
        {
            "kind": issue.kind,
            "status": issue.status,
            "failure_risk": issue.failure_risk,
            "score": issue.score,
            "excess_kw": issue.excess_kw,
            "time_left_days": list(time_left) if time_left else None,
        },
        source="edge_detection",
    )
    add(
        "asset",
        f"{asset.id} is a {asset.type} rated {asset.rated_kw or 'unknown'} kW.",
        {
            "id": asset.id,
            "type": asset.type,
            "age_years": asset.age_years,
            "criticality": asset.criticality,
            "rated_kw": asset.rated_kw,
            "spd_id": asset.spd_id,
        },
        source="asset_register",
    )
    add(
        "window",
        "The analysis window is the configured training period before the issue.",
        {
            "start": _iso(window_start),
            "end": _iso(window_end),
            "startup_hours_excluded": startup_hours,
        },
        source="system",
    )
    add(
        "residuals",
        "Residual summary and daily values (positive means more power than expected).",
        {
            "summary": residual_stats,
            "daily": daily_values,
            "latest": [
                {
                    "ts": _iso(reading.ts),
                    "power_kw": round(reading.power, 3),
                    "expected_kw": None if reading.expected is None else round(reading.expected, 3),
                    "residual_kw": None if reading.residual is None else round(reading.residual, 3),
                    "trust": reading.trust,
                    "startup": reading.startup_flag,
                }
                for reading in readings[-LATEST_READINGS:]
            ],
            "reading_count": len(readings),
        },
        source="sensor_automatic",
    )
    add(
        "surge",
        "Recent surge events, cumulative dose and SPD consumption.",
        {
            "events": [
                {
                    "ts": _iso(event.ts),
                    "peak_v": event.peak_v,
                    "rise_us": event.rise_us,
                    "duration_us": event.duration_us,
                    "surge_class": event.surge_class,
                    "dose_increment": event.dose_increment,
                    "start_cmd": event.start_cmd,
                }
                for event in surges[:PACKET_SURGE_EVENTS]
            ],
            "counts": {
                surge_class: sum(1 for event in surges if event.surge_class == surge_class)
                for surge_class in sorted({event.surge_class for event in surges})
            },
            "asset_dose": dose.dose if dose else None,
            "spd_consumed_pct": dose.spd_consumed_pct if dose else None,
        },
        source="sensor_automatic",
    )
    add(
        "sensor_health",
        "SensorDoctor trust status for every sensor on this asset.",
        {
            "sensors": [
                {
                    "sensor_id": sensor.id,
                    "type": sensor.type,
                    "node_id": sensor.node_id,
                    "trust": sensor.trust,
                    "reasons": sensor.trust_reasons,
                }
                for sensor in sensors
            ]
        },
        source="sensor_doctor",
    )
    add(
        "context",
        "Load context. Weather and occupancy are not stored by the core summary feed.",
        {
            "mean_power_kw": round(sum(powers) / len(powers), 4) if powers else None,
            "max_power_kw": round(max(powers), 4) if powers else None,
            "outdoor_temp_c": None,
            "occupancy": None,
            "weather_available": False,
            "occupancy_available": False,
        },
        source="sensor_automatic",
    )
    add(
        "history",
        "Maintenance history and earlier trials for this asset.",
        {
            "work_orders": [
                {
                    "id": order.id,
                    "state": order.state,
                    "created_at": _iso(order.created_at),
                    "fixed_at": _iso(order.fixed_at),
                    "recovered_at": _iso(order.recovered_at),
                }
                for order in work_orders[:5]
            ],
            "earlier_trials": [
                {
                    "id": trial.id,
                    "disposition": trial.disposition,
                    "cause": (trial.verdict_json or {}).get("cause"),
                    "confidence": (trial.verdict_json or {}).get("confidence"),
                    "started_at": _iso(trial.started_at),
                }
                for trial in earlier_trials[:5]
            ],
        },
        source="system_records",
    )
    inspections = maintenance_history(session, issue.asset_id, cfg.maintenance.packet_records)
    add(
        "inspections",
        "Latest technician inspections on site, newest last, each compared with the "
        "asset's earlier inspections when it was saved (status, flagged fields, z or % change).",
        {
            "records": [
                {
                    "recorded_at": _iso(row.recorded_at),
                    "technician": row.technician,
                    "condition": row.condition,
                    "action_taken": row.action_taken,
                    "vibration_mm_s": row.vibration_mm_s,
                    "temp_c": row.temp_c,
                    "current_a": row.current_a,
                    "notes": row.notes[:280],
                    "comparison_status": (row.comparison_json or {}).get("status"),
                    "flagged_fields": (row.comparison_json or {}).get("flagged_fields", []),
                    "condition_worsened": (row.comparison_json or {}).get("condition_worsened"),
                    "findings": {
                        name: {
                            key: finding.get(key)
                            for key in ("method", "mean", "z", "previous", "pct_change")
                        }
                        for name, finding in (
                            (row.comparison_json or {}).get("findings") or {}
                        ).items()
                    },
                }
                for row in inspections
            ],
            "count": len(inspections),
        },
        source="technician_reported",
    )
    add(
        "references",
        "Similar technician-confirmed cases retrieved by the learning loop (nearest neighbour).",
        {"cases": reference_cases_for_packet(issue, session, cfg)},
        source="learning_loop",
    )

    references = next(item for item in items if item.section == "references").data["cases"]
    untrusted = [sensor.id for sensor in sensors if sensor.trust == "UNTRUSTED"]
    sufficient = len(residuals) >= cfg.trial.min_evidence_readings or len(inspections) > 0
    available: list[str] = []
    missing: list[str] = []

    def note(present: bool, have: str, lack: str) -> None:
        (available if present else missing).append(have if present else lack)

    note(
        len(residuals) > 0,
        f"{len(residuals)} measured power readings with a baseline residual in the window",
        "No measured readings with a baseline residual in the window",
    )
    note(bool(surges), f"{len(surges)} surge events on record", "No surge events on record")
    # SensorDoctor reports a sensor only when its trust changes, so no rows
    # means no fault was ever reported, not that the sensors went unchecked.
    available.append(
        f"SensorDoctor status for {len(sensors)} sensors"
        + (f" ({len(untrusted)} UNTRUSTED)" if untrusted else "")
        if sensors
        else "SensorDoctor has reported no sensor fault on this asset"
    )
    note(
        len(inspections) > 0,
        f"{len(inspections)} technician inspections on record",
        "No technician inspection on record for this asset",
    )
    note(
        bool(earlier_trials),
        f"{len(earlier_trials)} earlier trials for this asset",
        "No earlier trial for this asset",
    )
    note(
        bool(work_orders),
        f"{len(work_orders)} earlier work orders",
        "No maintenance work order history",
    )
    note(
        bool(references),
        f"{len(references)} similar confirmed cases",
        "No similar confirmed case yet",
    )
    note(time_left is not None, "A time-left projection from the edge", "No time-left projection")
    missing.append("Weather and occupancy are not stored by the core, so load context is limited")
    add(
        "coverage",
        "What evidence this packet holds, what it lacks, and the assumptions behind it.",
        {
            "sufficient": sufficient,
            "minimum_readings": cfg.trial.min_evidence_readings,
            "available": available,
            "missing": missing,
            "assumptions": [
                "Surge dose is a modelling assumption, not a validated surge-wear law.",
                (
                    "Expected power comes from a baseline learned on the first "
                    f"{cfg.chillersense.training_days} days, assumed healthy."
                ),
                "Time-left ranges are trend projections, not measured remaining life.",
            ],
        },
        source="derived",
    )

    return EvidencePacket(
        issue_id=issue.id,
        asset_id=issue.asset_id,
        generated_at=window_end,
        window_start=window_start,
        window_end=window_end,
        time_left_days=time_left,
        items=items,
    )
