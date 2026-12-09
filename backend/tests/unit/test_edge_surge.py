"""Surge classifier unit tests (FR-SG-01, FR-SG-02, FR-SG-03, TR-AI-01, NFR-PERF-01).

Pure functions, fixed inputs, no network and no fixtures from the simulator: the
classifier must be provable on its own (TR-QA-01).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shared.schemas.messages_v1 import RawSurgeEvent, Strike

from backend.edge.surge import (
    LIGHTNING_SURGE,
    MOTOR_STARTUP,
    UNKNOWN,
    classify_surge,
)

T0 = datetime(2026, 1, 5, 14, 0, 0, tzinfo=UTC)


def _event(**overrides: Any) -> RawSurgeEvent:
    """Impulsive lightning-shaped event by default; override per test."""
    data: dict[str, Any] = {
        "event_id": "SRG-1",
        "asset_id": "CH-1",
        "ts": T0,
        "peak_v": 2500.0,
        "rise_us": 8.0,
        "duration_us": 80.0,
        "energy_j": 320.0,
        "start_cmd": False,
    }
    data.update(overrides)
    return RawSurgeEvent(**data)


def _strike(**overrides: Any) -> Strike:
    data: dict[str, Any] = {
        "strike_id": "STR-1",
        "ts": T0,
        "lat": 3.14,
        "lon": 101.69,
        "strength_ka": -32.0,
        "distance_km": 2.0,
    }
    data.update(overrides)
    return Strike(**data)


def test_correlated_strike_with_impulsive_waveform_is_lightning(app_config: Any) -> None:
    """FR-SG-02: strike inside window+radius and a fast, high surge -> LIGHTNING_SURGE."""
    result = classify_surge(_event(), [_strike()], app_config)
    assert result.cls == LIGHTNING_SURGE
    assert result.matched_strike_id == "STR-1"
    assert result.reasons


def test_startup_signature_is_motor_startup_and_wins_over_a_nearby_strike(
    app_config: Any,
) -> None:
    """FR-SG-01: start command + low peak + long duration wins even with a strike."""
    event = _event(start_cmd=True, peak_v=500.0, duration_us=150_000.0, rise_us=200.0)
    result = classify_surge(event, [_strike()], app_config)
    assert result.cls == MOTOR_STARTUP
    assert result.matched_strike_id is None


def test_startup_requires_all_three_conditions(app_config: Any) -> None:
    """FR-SG-01: no start command / high peak / short duration each break the signature."""
    strike = [_strike(distance_km=2.0)]
    no_cmd = _event(start_cmd=False, peak_v=500.0, duration_us=200_000.0)
    high_peak = _event(start_cmd=True, peak_v=900.0, duration_us=200_000.0)
    too_short = _event(start_cmd=True, peak_v=500.0, duration_us=1000.0)
    for event in (no_cmd, high_peak, too_short):
        assert classify_surge(event, strike, app_config).cls != MOTOR_STARTUP


def test_strike_outside_radius_gives_unknown(app_config: Any) -> None:
    """FR-SG-03: the simulator scatters strikes to 8 km; a far strike cannot correlate."""
    result = classify_surge(_event(), [_strike(distance_km=6.5)], app_config)
    assert result.cls == UNKNOWN
    assert result.matched_strike_id is None
    assert any(reason.startswith("strike outside radius") for reason in result.reasons)


def test_strike_outside_window_gives_unknown(app_config: Any) -> None:
    """FR-SG-02: 5 s correlation window."""
    late = _strike(ts=T0 + timedelta(seconds=9))
    result = classify_surge(_event(), [late], app_config)
    assert result.cls == UNKNOWN
    assert any(reason.startswith("strike outside window") for reason in result.reasons)


def test_strike_within_window_boundary_matches(app_config: Any) -> None:
    """The window and radius are inclusive at the configured bounds."""
    surge = app_config.surge
    edge = _strike(
        ts=T0 + timedelta(seconds=surge.correlation_window_s),
        distance_km=surge.correlation_radius_km,
    )
    assert classify_surge(_event(), [edge], app_config).cls == LIGHTNING_SURGE


def test_correlated_strike_with_slow_rise_is_not_lightning(app_config: Any) -> None:
    """FR-SG-02: correlation alone is not enough; the waveform must be impulsive."""
    result = classify_surge(_event(rise_us=45.0), [_strike()], app_config)
    assert result.cls == UNKNOWN
    assert result.matched_strike_id is None


def test_correlated_strike_with_low_peak_is_not_lightning(app_config: Any) -> None:
    """FR-SG-02: the peak must reach lightning_min_peak_v."""
    result = classify_surge(_event(peak_v=1200.0), [_strike()], app_config)
    assert result.cls == UNKNOWN


def test_no_strikes_at_all_gives_unknown(app_config: Any) -> None:
    """FR-SG-03: an impulsive event with no strike nearby is counted, not dosed."""
    result = classify_surge(_event(), [], app_config)
    assert result.cls == UNKNOWN
    assert result.reasons == ["no strike in the window"]


def test_nearest_correlated_strike_is_the_one_matched(app_config: Any) -> None:
    """Several candidates: the closest in time inside the radius is reported."""
    strikes = [
        _strike(strike_id="STR-far", ts=T0 - timedelta(seconds=4), distance_km=4.5),
        _strike(strike_id="STR-near", ts=T0 + timedelta(seconds=1), distance_km=1.2),
        _strike(strike_id="STR-out", ts=T0, distance_km=7.9),
    ]
    result = classify_surge(_event(), strikes, app_config)
    assert result.cls == LIGHTNING_SURGE
    assert result.matched_strike_id == "STR-near"


def test_thresholds_come_from_config_not_code(app_config: Any) -> None:
    """TR-ARC-06: tightening the config changes the verdict with no code change."""
    tuned = app_config.model_copy(deep=True)
    tuned.surge.lightning_min_peak_v = 5000.0
    assert classify_surge(_event(), [_strike()], app_config).cls == LIGHTNING_SURGE
    assert classify_surge(_event(), [_strike()], tuned).cls == UNKNOWN


def test_naive_and_aware_timestamps_do_not_raise(app_config: Any) -> None:
    """A naive event timestamp is compared safely instead of raising TypeError."""
    naive_event = _event(ts=T0.replace(tzinfo=None))
    assert classify_surge(naive_event, [_strike()], app_config).cls == LIGHTNING_SURGE


def test_classification_is_fast_enough(app_config: Any) -> None:
    """NFR-PERF-01: one event classifies in well under 200 ms."""
    strikes = [_strike(strike_id=f"STR-{i}", ts=T0 + timedelta(seconds=i)) for i in range(50)]
    event = _event()
    classify_surge(event, strikes, app_config)  # warm up imports and first call
    start = time.perf_counter()
    for _ in range(100):
        classify_surge(event, strikes, app_config)
    per_event_ms = (time.perf_counter() - start) * 1000 / 100
    assert per_event_ms < 200.0


@pytest.mark.parametrize("start_cmd", [True, False])
def test_startup_never_matched_without_start_command(app_config: Any, start_cmd: bool) -> None:
    """FR-SG-02: only a recorded start command can produce MOTOR_STARTUP."""
    event = _event(start_cmd=start_cmd, peak_v=400.0, duration_us=160_000.0, rise_us=180.0)
    result = classify_surge(event, [], app_config)
    assert (result.cls == MOTOR_STARTUP) is start_cmd
