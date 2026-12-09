
"""Operational database SQLAlchemy models (TDD section 6, TR-DAT-06)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    criticality: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    age_years: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    spd_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rated_kw: Mapped[float | None] = mapped_column(Float, nullable=True)


class Sensor(Base):
    __tablename__ = "sensors"
    __table_args__ = (Index("ix_sensors_asset_id", "asset_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    min: Mapped[float] = mapped_column(Float, nullable=False)
    max: Mapped[float] = mapped_column(Float, nullable=False)
    trust: Mapped[str] = mapped_column(String(16), nullable=False, default="TRUSTED")
    trust_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class ReadingSummaryModel(Base):
    __tablename__ = "reading_summaries"
    __table_args__ = (
        Index("ix_reading_summaries_asset_id", "asset_id"),
        Index("ix_reading_summaries_ts", "ts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    power: Mapped[float] = mapped_column(Float, nullable=False)
    expected: Mapped[float | None] = mapped_column(Float, nullable=True)
    residual: Mapped[float | None] = mapped_column(Float, nullable=True)
    trust: Mapped[str] = mapped_column(String(16), nullable=False, default="TRUSTED")
    startup_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StrikeModel(Base):
    __tablename__ = "strikes"
    __table_args__ = (Index("ix_strikes_ts", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    strength_ka: Mapped[float] = mapped_column(Float, nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)


class SurgeEventModel(Base):
    __tablename__ = "surge_events"
    __table_args__ = (
        Index("ix_surge_events_asset_id", "asset_id"),
        Index("ix_surge_events_ts", "ts"),
        # The edge resends anything it could not deliver; the id makes a resend a no-op.
        Index("ux_surge_events_event_id", "event_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Nullable only for rows written before the column existed.
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    peak_v: Mapped[float] = mapped_column(Float, nullable=False)
    rise_us: Mapped[float] = mapped_column(Float, nullable=False)
    duration_us: Mapped[float] = mapped_column(Float, nullable=False)
    energy_j: Mapped[float] = mapped_column(Float, nullable=False)
    start_cmd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    surge_class: Mapped[str] = mapped_column("class", String(32), nullable=False)
    dose_increment: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class DoseState(Base):
    __tablename__ = "dose_state"

    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    dose: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    spd_consumed_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (Index("ix_issues_asset_id", "asset_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_risk: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tenant_impact: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    energy_waste: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    excess_kw: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    time_left_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_left_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="AWAITING_TRIAL")
    review_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The latest anomaly candidate's window, trend and residual statistics.
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Trial(Base):
    __tablename__ = "trials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), nullable=False)
    packet_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    prosecutor_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    defence_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    witness_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    verdict_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False, default="HUMAN_REVIEW")
    review_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    timings_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_ms: Mapped[str | None] = mapped_column(Text, nullable=True)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (Index("ix_tickets_asset_id", "asset_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    sensor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id"), nullable=False)
    confirmed_cause: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    false_alarm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    features_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Override(Base):
    __tablename__ = "overrides"
    __table_args__ = (Index("ix_overrides_ts", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), nullable=False)
    trial_id: Mapped[int | None] = mapped_column(ForeignKey("trials.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    new_cause: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id"), nullable=True)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    assumptions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MaintenanceRecord(Base):
    """One technician inspection: what was measured on site and what was done.

    ``comparison_json`` is the result of comparing this record with the asset's
    earlier records at the time it was saved, so history shows what was flagged
    then, not what would be flagged today.
    """

    __tablename__ = "maintenance_records"
    __table_args__ = (Index("ix_maintenance_records_asset_id", "asset_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), nullable=False)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id"), nullable=True)
    technician: Mapped[str] = mapped_column(String(64), nullable=False)
    vibration_mm_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_a: Mapped[float | None] = mapped_column(Float, nullable=True)
    condition: Mapped[str] = mapped_column(String(16), nullable=False)
    action_taken: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    comparison_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issues.id"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class LinkStatusModel(Base):
    __tablename__ = "link_status"
    __table_args__ = (Index("ix_link_status_ts", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    signal_dbm: Mapped[float] = mapped_column(Float, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    loss_pct: Mapped[float] = mapped_column(Float, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="UP")
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ByteCounterModel(Base):
    __tablename__ = "byte_counters"
    __table_args__ = (Index("ix_byte_counters_ts", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    raw_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lane: Mapped[str] = mapped_column(String(16), nullable=False, default="MACHINE")
