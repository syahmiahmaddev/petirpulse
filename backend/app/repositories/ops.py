"""Operational store access for the core loop (TR-DAT-05, EIR-07).

Repository functions take a session and never commit: the service that calls
them owns the transaction, so one ingest message is stored completely or not at
all. Queries use the SQLAlchemy 2.0 ``select`` style so SQLite can be swapped for
PostgreSQL without touching business logic. No raw SQL strings (TR-DAT-05).
"""

from __future__ import annotations

from typing import Any

from shared.schemas.messages_v1 import (
    ByteCounter,
    DoseUpdate,
    LinkStatus,
    ReadingSummary,
    SensorStatus,
    Strike,
    SurgeEventRecord,
    TrustStatus,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.models import (
    Asset,
    ByteCounterModel,
    DoseState,
    Issue,
    LinkStatusModel,
    ReadingSummaryModel,
    Sensor,
    StrikeModel,
    SurgeEventModel,
    Ticket,
    WorkOrder,
    utcnow,
)
from backend.app.work_orders import FIXED, OPEN

_TRUST_ORDER: dict[str, int] = {"TRUSTED": 0, "SUSPECT": 1, "UNTRUSTED": 2}

# Issue statuses that still need something to happen.
ISSUE_OPEN_STATUSES = ("AWAITING_TRIAL",)
ISSUE_CLOSED_STATUSES = ("RESOLVED", "REJECTED")


def worst_trust(trust: dict[str, TrustStatus]) -> str:
    """The least trusted channel of a reading, as one string (FR-SD-05)."""
    return max(trust.values(), key=lambda status: _TRUST_ORDER.get(status, 0), default="TRUSTED")


# -- reference data ----------------------------------------------------------


def ensure_asset(session: Session, asset_id: str, cfg: AppConfig) -> Asset | None:
    """The asset row for ``asset_id``, created from config if it is missing."""
    asset = session.get(Asset, asset_id)
    if asset is not None:
        return asset
    configured = cfg.assets.get(asset_id)
    if configured is None:
        return None
    asset = Asset(
        id=asset_id,
        name=asset_id,
        type=configured.type,
        parent_id=None,
        criticality=configured.criticality if configured.criticality is not None else 0.5,
        age_years=configured.age_years or 0.0,
        spd_id=configured.spd,
        rated_kw=configured.rated_kw,
    )
    session.add(asset)
    session.flush()
    return asset


def seed_assets(session: Session, cfg: AppConfig) -> int:
    """Create every configured asset that is not stored yet; returns how many."""
    created = 0
    for asset_id in cfg.assets:
        if session.get(Asset, asset_id) is None:
            ensure_asset(session, asset_id, cfg)
            created += 1
    session.commit()
    return created


def asset_cfg(cfg: AppConfig, asset_id: str) -> Any:
    return cfg.assets.get(asset_id)


# -- ingest writes -----------------------------------------------------------


def insert_summary(session: Session, message: ReadingSummary) -> ReadingSummaryModel:
    row = ReadingSummaryModel(
        asset_id=message.asset_id,
        ts=message.ts,
        power=message.power,
        expected=message.expected,
        residual=message.residual,
        trust=worst_trust(message.trust),
        startup_flag=message.startup_flag,
        source_ts=message.source_ts,
    )
    session.add(row)
    session.flush()
    return row


def insert_surge(session: Session, message: SurgeEventRecord) -> SurgeEventModel | None:
    """Store a surge record; ``None`` when this event id is already stored."""
    if message.event_id and _surge_exists(session, message.event_id):
        return None
    row = SurgeEventModel(
        event_id=message.event_id,
        asset_id=message.asset_id,
        ts=message.ts,
        peak_v=message.peak_v,
        rise_us=message.rise_us,
        duration_us=message.duration_us,
        energy_j=message.energy_j,
        start_cmd=message.start_cmd,
        surge_class=message.surge_class,
        dose_increment=message.dose_increment,
    )
    session.add(row)
    session.flush()
    return row


def _surge_exists(session: Session, event_id: str) -> bool:
    statement = select(SurgeEventModel.id).where(SurgeEventModel.event_id == event_id).limit(1)
    return session.execute(statement).first() is not None


def insert_strike(session: Session, message: Strike) -> StrikeModel:
    row = StrikeModel(
        ts=message.ts,
        lat=message.lat,
        lon=message.lon,
        strength_ka=message.strength_ka,
        distance_km=message.distance_km,
    )
    session.add(row)
    session.flush()
    return row


def upsert_dose(session: Session, message: DoseUpdate) -> DoseState:
    """FR-SG-04: cumulative dose per asset (or SPD), kept across restarts."""
    row = session.get(DoseState, message.asset_id)
    if row is None:
        row = DoseState(asset_id=message.asset_id, dose=message.dose)
        session.add(row)
    # A late or re-sent update must never make the cumulative dose go backwards.
    row.dose = max(float(row.dose), float(message.dose))
    if message.spd_consumed_pct is not None:
        row.spd_consumed_pct = float(message.spd_consumed_pct)
    row.updated_at = utcnow()
    session.flush()
    return row


def upsert_sensor(session: Session, message: SensorStatus, cfg: AppConfig) -> Sensor | None:
    """The sensor row behind a status message, created on first sight."""
    sensor = session.get(Sensor, message.sensor_id)
    if sensor is None:
        asset_id, _, channel = message.sensor_id.partition(":")
        if ensure_asset(session, asset_id, cfg) is None:
            return None
        low, high = cfg.sensor_doctor.ranges.get(channel, (0.0, 0.0))
        sensor = Sensor(
            id=message.sensor_id,
            asset_id=asset_id,
            type=channel,
            node_id=message.node_id,
            min=float(low),
            max=float(high),
        )
        session.add(sensor)
    sensor.trust = message.trust
    sensor.trust_reasons = list(message.reasons)
    sensor.node_id = message.node_id
    session.flush()
    return sensor


def insert_link(session: Session, message: LinkStatus) -> LinkStatusModel:
    row = LinkStatusModel(
        node_id=message.node_id,
        signal_dbm=message.signal_dbm,
        latency_ms=message.latency_ms,
        loss_pct=message.loss_pct,
        state=message.state,
        ts=utcnow(),
        simulated=message.simulated,
    )
    session.add(row)
    session.flush()
    return row


def insert_bytes(session: Session, message: ByteCounter) -> ByteCounterModel:
    row = ByteCounterModel(
        ts=message.ts,
        raw_bytes=message.raw_bytes,
        summary_bytes=message.summary_bytes,
        lane=message.lane,
    )
    session.add(row)
    session.flush()
    return row


# -- tickets (FR-SD-07) -------------------------------------------------------


def open_ticket(
    session: Session, sensor_id: str, asset_id: str, reason: str
) -> tuple[Ticket, bool]:
    """One open sensor ticket per sensor; returns ``(ticket, created_now)``."""
    statement = select(Ticket).where(Ticket.sensor_id == sensor_id, Ticket.status == "OPEN")
    existing = session.scalars(statement).first()
    if existing is not None:
        if reason not in existing.reason:
            existing.reason = f"{existing.reason}; {reason}"
        return existing, False
    ticket = Ticket(asset_id=asset_id, sensor_id=sensor_id, kind="SENSOR", reason=reason)
    session.add(ticket)
    session.flush()
    return ticket, True


def close_tickets(session: Session, sensor_id: str) -> int:
    """Close the sensor's open tickets once it reads trusted again."""
    statement = select(Ticket).where(Ticket.sensor_id == sensor_id, Ticket.status == "OPEN")
    closed = 0
    for ticket in session.scalars(statement):
        ticket.status = "CLOSED"
        ticket.closed_at = utcnow()
        closed += 1
    return closed


# -- issues -------------------------------------------------------------------


def open_issue(session: Session, asset_id: str, kind: str) -> Issue | None:
    """The issue for this asset and kind that is still awaiting a decision."""
    statement = select(Issue).where(
        Issue.asset_id == asset_id,
        Issue.kind == kind,
        Issue.status.not_in(ISSUE_CLOSED_STATUSES),
    )
    return session.scalars(statement).first()


def latest_summary(session: Session, asset_id: str) -> ReadingSummaryModel | None:
    statement = (
        select(ReadingSummaryModel)
        .where(ReadingSummaryModel.asset_id == asset_id)
        .order_by(ReadingSummaryModel.ts.desc(), ReadingSummaryModel.id.desc())
        .limit(1)
    )
    return session.scalars(statement).first()


def spd_consumed_pct(session: Session, spd_id: str | None) -> float | None:
    if spd_id is None:
        return None
    row = session.get(DoseState, spd_id)
    return None if row is None else row.spd_consumed_pct


def dose_state(session: Session, asset_id: str) -> DoseState | None:
    return session.get(DoseState, asset_id)


def dose_totals(session: Session, spd_ids: set[str]) -> tuple[dict[str, float], dict[str, float]]:
    """Cumulative dose split into assets and SPDs, for a restarting edge."""
    assets: dict[str, float] = {}
    spds: dict[str, float] = {}
    for row in session.scalars(select(DoseState)):
        target = spds if row.asset_id in spd_ids else assets
        target[row.asset_id] = float(row.dose)
    return assets, spds


# -- recovery (FR-WO-04) ------------------------------------------------------


def baseline_residuals(session: Session, asset_id: str, limit: int) -> list[float]:
    """Residuals of trusted, non-startup summaries from the start of the record."""
    statement = (
        select(ReadingSummaryModel.residual)
        .where(
            ReadingSummaryModel.asset_id == asset_id,
            ReadingSummaryModel.residual.is_not(None),
            ReadingSummaryModel.startup_flag.is_(False),
            ReadingSummaryModel.trust != "UNTRUSTED",
        )
        .order_by(ReadingSummaryModel.ts.asc(), ReadingSummaryModel.id.asc())
        .limit(limit)
    )
    return [float(value) for value in session.scalars(statement) if value is not None]


def residuals_since(
    session: Session, asset_id: str, since: Any, until: Any | None = None
) -> list[ReadingSummaryModel]:
    """Usable summaries for ``asset_id`` with a sensor time strictly after ``since``.

    ``since`` is a sensor timestamp, never the wall clock: readings carry the
    simulated clock, and comparing two clocks would select the wrong window.
    Strictly after, because the reading at ``since`` itself was taken before the
    repair and may still carry the fault. ``until`` bounds the window for a closed
    work order, whose record is frozen at the reading that confirmed recovery.
    """
    conditions = [
        ReadingSummaryModel.asset_id == asset_id,
        ReadingSummaryModel.ts > since,
        ReadingSummaryModel.residual.is_not(None),
        ReadingSummaryModel.startup_flag.is_(False),
        ReadingSummaryModel.trust != "UNTRUSTED",
    ]
    if until is not None:
        conditions.append(ReadingSummaryModel.ts <= until)
    statement = (
        select(ReadingSummaryModel)
        .where(*conditions)
        .order_by(ReadingSummaryModel.ts.asc(), ReadingSummaryModel.id.asc())
    )
    return list(session.scalars(statement))


def work_orders_awaiting_recovery(session: Session, asset_id: str | None = None) -> list[WorkOrder]:
    statement = select(WorkOrder).where(WorkOrder.state == FIXED)
    if asset_id is not None:
        statement = statement.join(Issue, Issue.id == WorkOrder.issue_id).where(
            Issue.asset_id == asset_id
        )
    return list(session.scalars(statement))


def issue_counts(session: Session) -> dict[str, dict[str, int]]:
    """Open issue and work-order counts per asset, for the asset list."""
    issues = dict(
        session.execute(
            select(Issue.asset_id, func.count())
            .where(Issue.status.not_in(ISSUE_CLOSED_STATUSES))
            .group_by(Issue.asset_id)
        ).all()
    )
    orders = dict(
        session.execute(
            select(Issue.asset_id, func.count())
            .join(WorkOrder, WorkOrder.issue_id == Issue.id)
            .where(WorkOrder.state.in_((OPEN, FIXED, "IN_PROGRESS")))
            .group_by(Issue.asset_id)
        ).all()
    )
    assets = set(issues) | set(orders)
    return {
        asset_id: {
            "open_issues": int(issues.get(asset_id, 0)),
            "open_work_orders": int(orders.get(asset_id, 0)),
        }
        for asset_id in assets
    }


__all__ = [
    "ISSUE_CLOSED_STATUSES",
    "ISSUE_OPEN_STATUSES",
    "asset_cfg",
    "baseline_residuals",
    "close_tickets",
    "dose_state",
    "dose_totals",
    "ensure_asset",
    "insert_bytes",
    "insert_link",
    "insert_strike",
    "insert_summary",
    "insert_surge",
    "issue_counts",
    "latest_summary",
    "open_issue",
    "open_ticket",
    "residuals_since",
    "seed_assets",
    "spd_consumed_pct",
    "upsert_dose",
    "upsert_sensor",
    "work_orders_awaiting_recovery",
    "worst_trust",
]
