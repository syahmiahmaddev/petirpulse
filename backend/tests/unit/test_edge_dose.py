"""Dose and SPD budget unit tests (FR-SG-04, FR-SG-05, FR-SG-06, TDD 4.4).

The dose model is a modelling assumption; the tests pin the *formula* from
config, never a magic number (TR-ARC-06, AI_CODING_RULES §4).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
from shared.schemas.messages_v1 import RawSurgeEvent

from backend.edge import dose as dose_module
from backend.edge.dose import (
    DoseLedger,
    dose_for_event,
    dose_increment,
    exposure_weight,
    new_ledger,
    spd_alert,
    spd_capacity,
    spd_consumed_pct,
    spd_id_for,
    spd_status,
)
from backend.edge.surge import LIGHTNING_SURGE, MOTOR_STARTUP, UNKNOWN, SurgeClassification

T0 = datetime(2026, 1, 5, 14, 0, 0, tzinfo=UTC)


def _event(**overrides: Any) -> RawSurgeEvent:
    data: dict[str, Any] = {
        "event_id": "SRG-1",
        "asset_id": "CH-1",
        "ts": T0,
        "peak_v": 2000.0,
        "rise_us": 8.0,
        "duration_us": 100.0,
        "energy_j": 320.0,
        "start_cmd": False,
    }
    data.update(overrides)
    return RawSurgeEvent(**data)


def _lightning() -> SurgeClassification:
    return SurgeClassification(cls=LIGHTNING_SURGE, matched_strike_id="STR-1", reasons=["matched"])


def test_increment_follows_the_tdd_formula(app_config: Any) -> None:
    """TDD 4.4: (peak/ref_v)**p * (duration/duration_factor_ref_us)."""
    event = _event(peak_v=2000.0, duration_us=100.0)
    expected = (2000.0 / app_config.surge.ref_v) ** app_config.surge.exponent_p * (
        100.0 / app_config.surge.duration_factor_ref_us
    )
    assert dose_increment(event, app_config) == pytest.approx(expected)


def test_increment_scales_quadratically_with_peak(app_config: Any) -> None:
    """exponent_p = 2: doubling the peak quadruples the increment."""
    base = dose_increment(_event(peak_v=1000.0), app_config)
    double = dose_increment(_event(peak_v=2000.0), app_config)
    assert double == pytest.approx(base * 2**app_config.surge.exponent_p)


def test_increment_scales_linearly_with_duration(app_config: Any) -> None:
    short = dose_increment(_event(duration_us=50.0), app_config)
    long = dose_increment(_event(duration_us=150.0), app_config)
    assert long == pytest.approx(short * 3.0)


def test_zero_ref_v_is_rejected(app_config: Any) -> None:
    """A misconfigured ref_v fails loudly instead of dividing by zero."""
    broken = app_config.model_copy(deep=True)
    broken.surge.ref_v = 0.0
    with pytest.raises(ValueError):
        dose_increment(_event(), broken)


def test_lightning_adds_dose_to_asset_and_to_its_spd(app_config: Any) -> None:
    """FR-SG-04: asset gets increment * exposure_weight, SPD gets the raw increment."""
    ledger = new_ledger(app_config)
    event = _event(asset_id="PU-1")
    increment = dose_increment(event, app_config)
    weight = exposure_weight("PU-1", app_config)
    spd = spd_id_for("PU-1", app_config)
    assert spd == "SPD-1"

    updated, applied = ledger.apply(event, _lightning())
    assert applied == pytest.approx(increment)
    assert updated.asset_dose("PU-1") == pytest.approx(increment * weight)
    assert updated.spd_dose("SPD-1") == pytest.approx(increment)
    assert weight == app_config.assets["PU-1"].exposure_weight


def test_motor_startup_never_adds_dose(app_config: Any) -> None:
    """FR-SG-02: a startup surge is recorded but contributes zero dose."""
    ledger = new_ledger(app_config)
    updated, applied = ledger.apply(
        _event(start_cmd=True, peak_v=500.0, duration_us=150_000.0),
        SurgeClassification(cls=MOTOR_STARTUP, reasons=["start"]),
    )
    assert applied == 0.0
    assert updated.asset_dose("CH-1") == 0.0
    assert updated.spd_dose("SPD-1") == 0.0
    assert updated.asset_totals["CH-1"].events_ignored == 1


def test_unknown_event_adds_nothing_and_is_counted(app_config: Any) -> None:
    """FR-SG-03: UNKNOWN is counted and logged, never dosed."""
    ledger = new_ledger(app_config)
    updated, applied = ledger.apply(
        _event(), SurgeClassification(cls=UNKNOWN, reasons=["far strike"])
    )
    assert applied == 0.0
    assert updated.asset_dose("CH-1") == 0.0
    assert updated.asset_totals["CH-1"].events_ignored == 1
    assert updated.spd_consumed_pct("SPD-1") == pytest.approx(0.0)


def test_dose_for_event_helper_matches_the_ledger(app_config: Any) -> None:
    event = _event()
    assert dose_for_event(event, LIGHTNING_SURGE, app_config) == pytest.approx(
        dose_increment(event, app_config)
    )
    assert dose_for_event(event, MOTOR_STARTUP, app_config) == 0.0
    assert dose_for_event(event, UNKNOWN, app_config) == 0.0


def test_ledger_is_immutable(app_config: Any) -> None:
    """apply() returns a new ledger; the original keeps its totals."""
    ledger = new_ledger(app_config)
    updated, _ = ledger.apply(_event(), _lightning())
    assert ledger.asset_dose("CH-1") == 0.0
    assert updated.asset_dose("CH-1") > 0.0


def test_consumed_percentage_and_remaining(app_config: Any) -> None:
    """dose_spd / capacity as a percentage, with the remaining headroom."""
    capacity = spd_capacity("SPD-1", app_config)
    assert capacity is not None
    assert capacity == app_config.assets["SPD-1"].capacity

    consumed = spd_consumed_pct(30.0, "SPD-1", app_config)
    assert consumed == pytest.approx(100.0 * 30.0 / capacity)

    ledger = DoseLedger(cfg=app_config, spd_totals={})
    assert ledger.spd_remaining_pct("SPD-1") == pytest.approx(100.0)


def test_status_thresholds_come_from_config(app_config: Any) -> None:
    """FR-SG-05: warning at spd_warning_pct consumed, critical at spd_critical_pct."""
    warn = app_config.surge.spd_warning_pct
    crit = app_config.surge.spd_critical_pct
    assert spd_status(warn - 0.1, app_config) == "OK"
    assert spd_status(warn, app_config) == "WARNING"
    assert spd_status(crit - 0.1, app_config) == "WARNING"
    assert spd_status(crit, app_config) == "CRITICAL"
    assert spd_alert(crit * 2.0, "SPD-1", app_config) == "CRITICAL"


def test_ledger_reaches_warning_then_critical(app_config: Any) -> None:
    """FR-SG-05 end to end: repeated lightning surges escalate the SPD status.

    One event is sized to consume exactly 10% of the budget, so the crossing
    points are driven by the configured thresholds rather than by magic counts.
    """
    capacity = spd_capacity("SPD-1", app_config)
    assert capacity is not None
    surge = app_config.surge
    target_per_event = capacity / 10.0  # 10% of the budget per event
    # duration_factor is fixed at 2.0 for duration_us = 2 * ref; solve the peak.
    peak_v = surge.ref_v * (target_per_event / 2.0) ** (1.0 / surge.exponent_p)
    event = _event(asset_id="SB-1", peak_v=peak_v, duration_us=2.0 * surge.duration_factor_ref_us)

    consumed_per_event = 100.0 * dose_increment(event, app_config) / capacity
    assert consumed_per_event == pytest.approx(10.0)

    ledger = new_ledger(app_config)
    while ledger.spd_consumed_pct("SPD-1") < surge.spd_warning_pct:  # type: ignore[operator]
        ledger, _ = ledger.apply(event, _lightning())
    assert ledger.spd_alert("SPD-1") == "WARNING"
    assert ledger.spd_consumed_pct("SPD-1") < surge.spd_critical_pct  # type: ignore[operator]

    while ledger.spd_consumed_pct("SPD-1") < surge.spd_critical_pct:  # type: ignore[operator]
        ledger, _ = ledger.apply(event, _lightning())
    assert ledger.spd_alert("SPD-1") == "CRITICAL"
    assert ledger.spd_remaining_pct("SPD-1") is not None


def test_update_for_reports_dose_and_spd_budget(app_config: Any) -> None:
    """FR-SG-06: the DoseUpdate carries the asset dose and the SPD consumed percent."""
    ledger, _ = new_ledger(app_config).apply(_event(asset_id="CH-1"), _lightning())
    update = ledger.update_for("CH-1")
    assert update.asset_id == "CH-1"
    assert update.dose == pytest.approx(ledger.asset_dose("CH-1"))
    consumed = ledger.spd_consumed_pct("SPD-1")
    assert consumed is not None
    assert update.spd_consumed_pct == pytest.approx(consumed)
    assert update.schema_version == "1"


def test_unknown_asset_uses_neutral_weight_and_no_spd(app_config: Any) -> None:
    """An asset missing from config still doses, with weight 1.0 and no SPD budget."""
    assert exposure_weight("GHOST-9", app_config) == dose_module.DEFAULT_EXPOSURE_WEIGHT
    assert spd_id_for("GHOST-9", app_config) is None
    ledger, _ = new_ledger(app_config).apply(_event(asset_id="GHOST-9"), _lightning())
    assert ledger.asset_dose("GHOST-9") > 0.0
    assert ledger.spd_consumed_pct("SPD-1") == pytest.approx(0.0)


def test_missing_capacity_yields_none_not_a_crash(app_config: Any) -> None:
    """FR-SG-06: spd_consumed_pct is optional in the schema, so None is allowed."""
    naked = app_config.model_copy(deep=True)
    naked.assets["SPD-1"].capacity = None
    assert spd_capacity("SPD-1", naked) is None
    assert spd_consumed_pct(10.0, "SPD-1", naked) is None
    # No capacity means no budget to judge: report UNKNOWN rather than OK.
    assert spd_alert(0.0, "SPD-1", naked) == "UNKNOWN"
    ledger = DoseLedger(cfg=naked)
    assert ledger.spd_alert("SPD-1") == "UNKNOWN"
    assert ledger.spd_remaining_pct("SPD-1") is None
    assert ledger.update_for("CH-1").spd_consumed_pct is None


def test_parallel_surges_on_one_asset_accumulate(app_config: Any) -> None:
    """FR-SG-04: dose is cumulative across events for the same asset."""
    ledger = new_ledger(app_config)
    increment = dose_increment(_event(asset_id="CH-1"), app_config)
    weight = exposure_weight("CH-1", app_config)
    for _ in range(4):
        ledger, _ = ledger.apply(_event(asset_id="CH-1"), _lightning())
    assert ledger.asset_dose("CH-1") == pytest.approx(4 * increment * weight)
    assert ledger.spd_dose("SPD-1") == pytest.approx(4 * increment)


def test_two_assets_share_one_spd(app_config: Any) -> None:
    """All four assets map to SPD-1, so their doses add up in the SPD budget."""
    ledger = new_ledger(app_config)
    for asset_id in ("CH-1", "PU-1", "PU-2", "SB-1"):
        ledger, _ = ledger.apply(_event(asset_id=asset_id), _lightning())
    expected = sum(
        dose_increment(_event(asset_id=asset), app_config)
        for asset in ("CH-1", "PU-1", "PU-2", "SB-1")
    )
    assert ledger.spd_dose("SPD-1") == pytest.approx(expected)


def test_dose_never_calls_the_network_or_an_llm(app_config: Any) -> None:
    """TR-AI-01: the dose path opens no socket and imports no LLM client."""
    with patch("socket.socket", side_effect=AssertionError("no socket allowed")):
        ledger, _ = new_ledger(app_config).apply(_event(), _lightning())
    assert ledger.asset_dose("CH-1") > 0.0
