"""Fault injectors (FR-SIM-05, FR-SIM-10).

Every injector is a *window*: one asset (or one node), a start time, an end time
(``None`` = still active), the one ``signal`` it affects and a few parameters.
Effects are computed from the window at sample time, which is what makes
determinism, repair (truncate the window) and "each fault changes only its own
signal" easy to prove.

Supported ``kind`` values. These names live only in this process and in the
scenario files; they are never written into a message sent to the edge
(TR-ARC-04, EIR-08):

``chiller_fouling``    chiller power creeps up (``power_kw``) — graded.
``pump_bearing_wear``  pump vibration ramps up (``vibration_mm_s``) — graded.
``drive_degradation``  post-storm drive degradation after a delay — graded.
``sensor_flatline``    one channel holds its value (optionally after a one-sample
                       step change, which is the AT-08 excursion).
``sensor_missing``     one channel emits ``None`` for the window (data gap).
``link_down``          every channel of the node is silent for the window
                       (FR-NET-06) and the node heartbeat turns ``DOWN``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

import numpy as np

SIGNAL_FIELDS = ("power_kw", "voltage_v", "vibration_mm_s", "temp_c")

FAULT_KINDS = frozenset(
    {
        "chiller_fouling",
        "pump_bearing_wear",
        "drive_degradation",
        "sensor_flatline",
        "sensor_missing",
        "link_down",
    }
)

# Per-reading faults, handled in ``apply_to_reading``.
READING_KINDS = frozenset({"sensor_flatline", "sensor_missing"})
# Node-level faults, handled by the streamer.
NODE_KINDS = frozenset({"link_down"})
# Graded faults, handled in ``effect_on_base_series``.
GRADED_KINDS = frozenset({"chiller_fouling", "pump_bearing_wear", "drive_degradation"})

# Default magnitudes. Proposals for the config owner (TR-ARC-06).
FAULT_DEFAULTS: dict[str, Any] = {
    "fouling_peak_excess_pct": 26.0,  # proposed: above the FR-CS-01 20 % threshold
    "bearing_peak_vibration": 9.5,  # proposed: shaft-pass rms, mm/s
    "degradation_peak_vibration": 7.0,  # proposed: post-storm drive damage
    "degradation_delay_hours": 6.0,  # proposed: damage shows after the storm
}


@dataclass
class FaultWindow:
    """One injected effect on one asset, or on one node for ``link_down``."""

    kind: str
    asset_id: str
    start: datetime
    end: datetime | None = None
    signal: str = "power_kw"
    duration_hours: float = 72.0
    params: dict[str, Any] = field(default_factory=dict)
    node_id: str | None = None

    def active(self, ts: datetime) -> bool:
        if ts < self.start:
            return False
        if self.end is not None and ts >= self.end:
            return False
        # A finite window also ends by duration even without an explicit end.
        return not (self.duration_hours and self.elapsed_hours(ts) >= self.duration_hours)

    def stop(self, ts: datetime) -> None:
        """FR-SIM-10: cut the window at the repair time."""
        self.end = ts

    def elapsed_hours(self, ts: datetime) -> float:
        return (ts - self.start).total_seconds() / 3600.0

    def progress(self, ts: datetime) -> float:
        """0 at ``start``, 1 at ``start + duration_hours`` (clamped)."""
        return float(np.clip(self.elapsed_hours(ts) / max(self.duration_hours, 1e-6), 0.0, 1.0))


def effect_on_base_series(
    window: FaultWindow, values: np.ndarray, timestamps: list[datetime]
) -> np.ndarray:
    """Apply one graded fault window to its own base signal; returns a copy.

    Callers pass only the array named by ``window.signal``, so a fault can never
    touch another channel.
    """
    if window.kind not in GRADED_KINDS:
        return values.copy()
    active = np.fromiter(
        (window.active(ts) for ts in timestamps), dtype=bool, count=len(timestamps)
    )
    if not active.any():
        return values.copy()
    progress = np.fromiter(
        (window.progress(ts) for ts in timestamps), dtype=float, count=len(timestamps)
    )
    if window.kind == "chiller_fouling":
        peak = (
            float(window.params.get("peak_excess_pct", FAULT_DEFAULTS["fouling_peak_excess_pct"]))
            / 100.0
        )
        return np.where(active, values * (1.0 + peak * progress), values)
    if window.kind == "pump_bearing_wear":
        peak = float(window.params.get("peak_vibration", FAULT_DEFAULTS["bearing_peak_vibration"]))
        ramp = values * (1.0 - progress) + peak * progress * (0.35 + 0.65 * progress)
        return np.where(active, ramp, values)
    delay = float(window.params.get("delay_hours", FAULT_DEFAULTS["degradation_delay_hours"]))
    peak = float(window.params.get("peak_vibration", FAULT_DEFAULTS["degradation_peak_vibration"]))
    after_delay = np.array(
        [window.active(ts) and window.elapsed_hours(ts) >= delay for ts in timestamps], dtype=bool
    )
    return np.where(after_delay, values + peak * progress, values)


def apply_to_reading(
    reading: dict[str, Any], ts: datetime, windows: list[FaultWindow]
) -> dict[str, Any]:
    """Apply per-reading faults (flat line, missing values) to one prepared reading.

    ``reading`` is a plain dict of already computed values, so this stays a pure
    function of its inputs and is unit-testable without a service (TR-QA-01).
    A flat line holds the first value seen inside its window, cached on the
    window itself so every later reading repeats exactly that value.
    """
    out = dict(reading)
    for window in windows:
        if window.signal not in out or not window.active(ts):
            continue
        if window.kind == "sensor_flatline":
            if window.elapsed_hours(ts) >= float(window.params.get("hold_after_hours", 0.0)):
                held = window.params.get("held_value")
                if held is None:
                    held = round(float(out[window.signal]), 3)
                    window.params["held_value"] = held
                out[window.signal] = held
        elif window.kind == "sensor_missing":
            out[window.signal] = None
    return out


def mark_repaired(windows: list[FaultWindow], asset_id: str, ts: datetime) -> list[FaultWindow]:
    """Stop every active window for ``asset_id`` at ``ts`` (FR-SIM-10)."""
    repaired: list[FaultWindow] = []
    for window in windows:
        if window.asset_id != asset_id or window.start >= ts:
            continue
        if window.end is None or window.end > ts:
            window.stop(ts)
            repaired.append(window)
    return repaired


def clone(window: FaultWindow) -> FaultWindow:
    return replace(window, params=dict(window.params))


__all__ = [
    "FAULT_DEFAULTS",
    "FAULT_KINDS",
    "GRADED_KINDS",
    "NODE_KINDS",
    "READING_KINDS",
    "SIGNAL_FIELDS",
    "FaultWindow",
    "apply_to_reading",
    "clone",
    "effect_on_base_series",
    "mark_repaired",
]
