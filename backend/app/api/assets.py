"""Assets and per-asset timeline (FR-RK-06 evidence, FR-SG-08 dose history).

Assets come from configuration (TR-ARC-06); their live status comes from the
stored summaries, dose state, issues and work orders.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.models import DoseState, ReadingSummaryModel, Sensor, SurgeEventModel
from backend.app.repositories import ops
from backend.edge.dose import spd_status

router = APIRouter(prefix="/api/assets", tags=["assets"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]

TIMELINE_DEFAULT_LIMIT = 200
TIMELINE_MAX_LIMIT = 2000
SURGE_DEFAULT_LIMIT = 100
SURGE_MAX_LIMIT = 1000

_TrustOrder: dict[str, int] = {"TRUSTED": 0, "SUSPECT": 1, "UNTRUSTED": 2}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC).isoformat()
        if value.tzinfo is None
        else value.astimezone(UTC).isoformat()
    )


def _latest_trust(session: Session, asset_ids: list[str]) -> dict[str, str]:
    """Worst trust over each asset's most recent reading (per channel)."""
    trust: dict[str, str] = {}
    for asset_id in asset_ids:
        row = ops.latest_summary(session, asset_id)
        trust[asset_id] = row.trust if row is not None else "TRUSTED"
    return trust


@router.get("")
def list_assets(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """FR-RK-06: every configured asset with its status (EIR-03)."""
    counts = ops.issue_counts(session)
    dose_rows = {row.asset_id: row for row in session.scalars(select(DoseState))}
    trust = _latest_trust(session, [key for key in cfg.assets])
    assets = []
    for asset_id, asset in cfg.assets.items():
        spd_id = asset.spd if asset.type != "spd" else asset_id
        spd_row = dose_rows.get(spd_id) if spd_id else None
        own = dose_rows.get(asset_id)
        consumed = spd_row.spd_consumed_pct if spd_row is not None else None
        assets.append(
            {
                "id": asset_id,
                "name": asset_id,
                "type": asset.type,
                "rated_kw": asset.rated_kw,
                "criticality": asset.criticality,
                "age_years": asset.age_years,
                "spd_id": asset.spd,
                "trust": trust.get(asset_id, "TRUSTED"),
                "dose": own.dose if own is not None else 0.0,
                "dose_model": "modelling assumption, not a validated surge-wear law",
                "spd_consumed_pct": consumed,
                "spd_status": spd_status(consumed, cfg) if consumed is not None else "UNKNOWN",
                "open_issues": counts.get(asset_id, {}).get("open_issues", 0),
                "open_work_orders": counts.get(asset_id, {}).get("open_work_orders", 0),
            }
        )
    return {"assets": assets}


@router.get("/{asset_id}")
def asset_detail(asset_id: str, session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """One asset with its sensor health (FR-UI-02).

    Added for the dashboard: the ``sensors`` table was written by ingest but never
    read back, and the edge only emits a ``sensor_status`` frame when a channel's
    trust *changes* (``backend/edge/sensor_doctor.py``). A healthy asset therefore
    sends nothing at all, so a live-stream-only sensor list would stay empty
    forever for exactly the assets an operator most wants to see are healthy.

    The SPD thresholds travel with the asset so the frontend can draw the warning
    and critical marks without hard-coding them (TR-ARC-06).
    """
    asset = cfg.assets.get(asset_id)
    if asset is None:
        raise ApiError(404, "not_found", f"asset {asset_id!r} is not configured")

    sensors = session.scalars(
        select(Sensor).where(Sensor.asset_id == asset_id).order_by(Sensor.id)
    ).all()
    dose_rows = {row.asset_id: row for row in session.scalars(select(DoseState))}
    spd_id = asset.spd if asset.type != "spd" else asset_id
    spd_row = dose_rows.get(spd_id) if spd_id else None
    own = dose_rows.get(asset_id)
    consumed = spd_row.spd_consumed_pct if spd_row is not None else None
    latest = ops.latest_summary(session, asset_id)

    return {
        "id": asset_id,
        "name": asset_id,
        "type": asset.type,
        "rated_kw": asset.rated_kw,
        "criticality": asset.criticality,
        "age_years": asset.age_years,
        "spd_id": asset.spd,
        "trust": latest.trust if latest is not None else "TRUSTED",
        "dose": own.dose if own is not None else 0.0,
        "dose_model": "modelling assumption, not a validated surge-wear law",
        "spd_consumed_pct": consumed,
        "spd_status": spd_status(consumed, cfg) if consumed is not None else "UNKNOWN",
        # Configured, not invented: the UI draws its marks from these (TR-ARC-06).
        "spd_warning_pct": cfg.surge.spd_warning_pct,
        "spd_critical_pct": cfg.surge.spd_critical_pct,
        "sensors": [
            {
                "sensor_id": row.id,
                "type": row.type,
                "node_id": row.node_id,
                "trust": row.trust,
                "reasons": list(row.trust_reasons or []),
                "range": {"min": row.min, "max": row.max},
            }
            for row in sensors
        ],
    }


@router.get("/{asset_id}/timeline")
def timeline(
    asset_id: str,
    session: SessionDep,
    cfg: ConfigDep,
    limit: Annotated[int, Query(ge=1, le=TIMELINE_MAX_LIMIT)] = TIMELINE_DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Actual vs expected, surges and dose for one asset."""
    if asset_id not in cfg.assets:
        raise ApiError(404, "not_found", f"asset {asset_id!r} is not configured")
    readings = session.scalars(
        select(ReadingSummaryModel)
        .where(ReadingSummaryModel.asset_id == asset_id)
        .order_by(ReadingSummaryModel.ts.desc(), ReadingSummaryModel.id.desc())
        .limit(limit)
    ).all()
    surges = session.scalars(
        select(SurgeEventModel)
        .where(SurgeEventModel.asset_id == asset_id)
        .order_by(SurgeEventModel.ts.desc(), SurgeEventModel.id.desc())
        .limit(SURGE_DEFAULT_LIMIT)
    ).all()
    dose = ops.dose_state(session, asset_id)
    return {
        "asset_id": asset_id,
        "readings": [
            {
                "ts": _iso(row.ts),
                "power_kw": row.power,
                "expected_kw": row.expected,
                "residual_kw": row.residual,
                "trust": row.trust,
                "startup_flag": row.startup_flag,
            }
            for row in reversed(readings)
        ],
        "surges": [
            {
                "ts": _iso(row.ts),
                "surge_class": row.surge_class,
                "peak_v": row.peak_v,
                "dose_increment": row.dose_increment,
            }
            for row in surges
        ],
        "dose": {
            "dose": dose.dose if dose is not None else 0.0,
            "updated_at": _iso(dose.updated_at) if dose is not None else None,
            "dose_model": "modelling assumption, not a validated surge-wear law",
        },
    }


__all__ = ["router"]
