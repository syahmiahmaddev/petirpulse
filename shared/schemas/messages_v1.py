"""Versioned message schemas (v1) shared by simulator, edge, and core API (TR-ARC-03, TR-INT-03)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

TrustStatus = Literal["TRUSTED", "SUSPECT", "UNTRUSTED"]
SurgeClass = Literal["LIGHTNING_SURGE", "MOTOR_STARTUP", "UNKNOWN"]
AnomalyKind = Literal["DRIFT", "VIBRATION", "SURGE", "SENSOR", "LINK"]
LinkState = Literal["UP", "DEGRADED", "DOWN"]
TrafficLane = Literal["MACHINE", "TENANT"]


# ---------------------------------------------------------------------------
# Simulator -> Edge messages (must resemble a real gateway; no ground truth)
# ---------------------------------------------------------------------------


class RawReading(BaseModel):
    schema_version: Literal["1"] = "1"
    asset_id: str
    node_id: str
    ts: datetime
    source_ts: datetime
    power_kw: float | None = None
    current_a: float | None = None
    voltage_v: float | None = None
    vibration_mm_s: float | None = None
    temp_c: float | None = None
    outdoor_temp_c: float | None = None
    occupancy: float | None = None
    startup_flag: bool = False


class RawSurgeEvent(BaseModel):
    schema_version: Literal["1"] = "1"
    event_id: str
    asset_id: str
    ts: datetime
    peak_v: float
    rise_us: float
    duration_us: float
    energy_j: float
    start_cmd: bool = False


class Strike(BaseModel):
    schema_version: Literal["1"] = "1"
    strike_id: str
    ts: datetime
    lat: float
    lon: float
    strength_ka: float
    distance_km: float


class NodeHeartbeat(BaseModel):
    schema_version: Literal["1"] = "1"
    node_id: str
    ts: datetime
    signal_dbm: float
    latency_ms: float
    loss_pct: float
    state: LinkState = "UP"
    simulated: bool = True


# ---------------------------------------------------------------------------
# Edge -> Core API messages
# ---------------------------------------------------------------------------


class ReadingSummary(BaseModel):
    schema_version: Literal["1"] = "1"
    asset_id: str
    ts: datetime
    source_ts: datetime
    power: float
    expected: float | None = None
    residual: float | None = None
    startup_flag: bool = False
    trust: dict[str, TrustStatus] = Field(default_factory=dict)


class SurgeEventRecord(BaseModel):
    schema_version: Literal["1"] = "1"
    event_id: str
    asset_id: str
    ts: datetime
    peak_v: float
    rise_us: float
    duration_us: float
    energy_j: float
    start_cmd: bool = False
    surge_class: SurgeClass = Field(alias="class")
    dose_increment: float

    model_config = {"populate_by_name": True}


class DoseUpdate(BaseModel):
    schema_version: Literal["1"] = "1"
    asset_id: str
    dose: float
    spd_consumed_pct: float | None = None


class AnomalyCandidate(BaseModel):
    schema_version: Literal["1"] = "1"
    asset_id: str
    kind: AnomalyKind
    window_start: datetime
    window_end: datetime
    excess_kw: float = 0.0
    residual_stats: dict[str, Any] = Field(default_factory=dict)
    trend: float = 0.0
    time_left_low: float | None = None
    time_left_high: float | None = None


class SensorStatus(BaseModel):
    schema_version: Literal["1"] = "1"
    sensor_id: str
    node_id: str
    trust: TrustStatus
    reasons: list[str] = Field(default_factory=list)


class LinkStatus(BaseModel):
    schema_version: Literal["1"] = "1"
    node_id: str
    state: LinkState
    signal_dbm: float
    latency_ms: float
    loss_pct: float
    simulated: bool = True


class ByteCounter(BaseModel):
    schema_version: Literal["1"] = "1"
    ts: datetime
    raw_bytes: int
    summary_bytes: int
    lane: TrafficLane


# ---------------------------------------------------------------------------
# Stream frame (the envelope every stream and WebSocket socket carries)
# ---------------------------------------------------------------------------

FRAME_VERSION = 1


def frame(message_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Wrap one message as ``{"v": 1, "type": ..., "data": ...}``.

    The envelope is transport metadata only: ``data`` is the untouched v1
    payload, so no scenario name, fault kind or ground truth can ride along
    (TR-ARC-04, TR-SEC-08).
    """
    return {"v": FRAME_VERSION, "type": message_type, "data": data}


def unwrap_frame(raw: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return ``(type, data)`` of a v1 frame.

    Raises ``ValueError`` for another version or shape: a frame the reader does
    not understand must be rejected, not guessed at (TR-INT-03).
    """
    if raw.get("v") != FRAME_VERSION:
        raise ValueError(f"unsupported frame version {raw.get('v')!r}")
    message_type = raw.get("type")
    data = raw.get("data")
    if not isinstance(message_type, str) or not isinstance(data, dict):
        raise ValueError("a frame needs a string 'type' and an object 'data'")
    return message_type, data
