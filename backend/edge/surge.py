"""Surge classification at the edge (FR-SG-01, FR-SG-02, FR-SG-03, TDD 4.4).

Rules first, classical signature matching only — no LLM, no network, no database,
no global state (TR-AI-01, TR-ARC-02). Every threshold is read from
``cfg.surge`` so nothing is hard-coded (TR-ARC-06).

Classification order (TDD 4.4), first match wins:

1. ``MOTOR_STARTUP`` — a start command is present, the peak is below
   ``startup_max_peak_v`` and the event lasts at least ``startup_min_duration_us``
   (soft inrush: low, slow, long). FR-SG-01.
2. ``LIGHTNING_SURGE`` — a strike within ``correlation_window_s`` **and**
   ``correlation_radius_km``, and the event carries the lightning signature:
   ``peak_v >= lightning_min_peak_v`` and ``rise_us <= lightning_max_rise_us``.
   FR-SG-02.
3. ``UNKNOWN`` — nothing matched. Logged and counted, never dosed (FR-SG-03).

The function is a pure function of its arguments so Thiyane's edge loop can call
it per event and the unit tests need no fixtures (NFR-PERF-01: well under 200 ms).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from shared.schemas.messages_v1 import RawSurgeEvent, Strike, SurgeClass

from backend.app.config import AppConfig

LIGHTNING_SURGE: SurgeClass = "LIGHTNING_SURGE"
MOTOR_STARTUP: SurgeClass = "MOTOR_STARTUP"
UNKNOWN: SurgeClass = "UNKNOWN"


@dataclass(frozen=True)
class SurgeClassification:
    """Outcome of one classification (interface consumed by ``backend/edge/main.py``)."""

    cls: SurgeClass
    matched_strike_id: str | None = None
    reasons: list[str] = field(default_factory=list)


def as_utc(ts: datetime) -> datetime:
    """Naive values are *assumed* UTC rather than reinterpreted in local time."""
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _seconds_between(left: datetime, right: datetime) -> float:
    """Absolute gap in seconds; never raises on mixed naive/aware input."""
    return abs((as_utc(left) - as_utc(right)).total_seconds())


def _startup_signature(event: RawSurgeEvent, cfg: AppConfig) -> bool:
    """FR-SG-01: start command + low peak + long duration = motor inrush."""
    surge = cfg.surge
    return (
        event.start_cmd
        and event.peak_v <= surge.startup_max_peak_v
        and event.duration_us >= surge.startup_min_duration_us
    )


def _lightning_signature(event: RawSurgeEvent, cfg: AppConfig) -> bool:
    """FR-SG-02: high peak with a fast rise, i.e. an impulsive surge."""
    surge = cfg.surge
    return (
        event.peak_v >= surge.lightning_min_peak_v and event.rise_us <= surge.lightning_max_rise_us
    )


def _correlated_strike(
    event: RawSurgeEvent, recent_strikes: Sequence[Strike], cfg: AppConfig
) -> Strike | None:
    """Nearest strike inside both the time window and the radius, else ``None``.

    ``distance_km`` is the value the strike detector reported, so a strike
    outside ``correlation_radius_km`` can never be credited (the simulator
    scatters strikes up to 8 km, so those surges must stay UNKNOWN).
    """
    surge = cfg.surge
    best: Strike | None = None
    best_gap = float("inf")
    for strike in recent_strikes:
        if strike.distance_km > surge.correlation_radius_km:
            continue
        gap = _seconds_between(event.ts, strike.ts)
        if gap > surge.correlation_window_s:
            continue
        if gap < best_gap:
            best, best_gap = strike, gap
    return best


def classify_surge(
    event: RawSurgeEvent,
    recent_strikes: Sequence[Strike],
    cfg: AppConfig,
) -> SurgeClassification:
    """Classify one surge event (FR-SG-01, FR-SG-02, FR-SG-03).

    Pure: the result depends only on the event, the candidate strikes and the
    config. ``recent_strikes`` may be any sequence — it is scanned once, so a
    bounded window of recent strikes keeps this O(n) with a tiny n.
    """
    surge = cfg.surge

    # Rule 1 — motor startup wins outright: a start command is direct evidence,
    # and FR-SG-02 forbids dosing it even when a strike happens to be nearby.
    if _startup_signature(event, cfg):
        return SurgeClassification(
            cls=MOTOR_STARTUP,
            reasons=[
                "start_cmd present",
                f"peak_v {event.peak_v:.1f} <= {surge.startup_max_peak_v:.1f}",
                f"duration_us {event.duration_us:.0f} >= {surge.startup_min_duration_us:.0f}",
            ],
        )

    strike = _correlated_strike(event, recent_strikes, cfg)

    # Rule 2 — lightning needs BOTH the correlated strike and the signature.
    if strike is not None:
        gap_s = _seconds_between(event.ts, strike.ts)
        if _lightning_signature(event, cfg):
            return SurgeClassification(
                cls=LIGHTNING_SURGE,
                matched_strike_id=strike.strike_id,
                reasons=[
                    (
                        f"strike {strike.strike_id} {gap_s:.2f}s away"
                        f" within {surge.correlation_window_s}s"
                    ),
                    f"distance_km {strike.distance_km:.2f} <= {surge.correlation_radius_km}",
                    f"peak_v {event.peak_v:.1f} >= {surge.lightning_min_peak_v:.1f}",
                    f"rise_us {event.rise_us:.2f} <= {surge.lightning_max_rise_us}",
                ],
            )
        reasons = [
            f"strike {strike.strike_id} correlated but the waveform is not impulsive",
            f"peak_v {event.peak_v:.1f} (min {surge.lightning_min_peak_v:.1f})",
            f"rise_us {event.rise_us:.2f} (max {surge.lightning_max_rise_us})",
        ]
    else:
        reasons = _miss_reasons(event, recent_strikes, cfg)

    # Rule 3 — no dose, counted and logged only (FR-SG-03).
    return SurgeClassification(cls=UNKNOWN, reasons=reasons)


def _miss_reasons(
    event: RawSurgeEvent, recent_strikes: Sequence[Strike], cfg: AppConfig
) -> list[str]:
    """Explain why no strike matched, so the UNKNOWN case is auditable."""
    surge = cfg.surge
    if not recent_strikes:
        return ["no strike in the window"]
    nearest = min(recent_strikes, key=lambda s: _seconds_between(event.ts, s.ts))
    gap_s = _seconds_between(event.ts, nearest.ts)
    reasons = [
        (f"no strike within {surge.correlation_window_s}s and {surge.correlation_radius_km}km")
    ]
    reasons.append(f"nearest strike {nearest.strike_id}: {gap_s:.2f}s, {nearest.distance_km:.2f}km")
    if nearest.distance_km > surge.correlation_radius_km:
        reasons.append(f"strike outside radius {surge.correlation_radius_km}km")
    if gap_s > surge.correlation_window_s:
        reasons.append(f"strike outside window {surge.correlation_window_s}s")
    return reasons


__all__ = [
    "LIGHTNING_SURGE",
    "MOTOR_STARTUP",
    "UNKNOWN",
    "SurgeClassification",
    "as_utc",
    "classify_surge",
]
