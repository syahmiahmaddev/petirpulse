"""Pure-function tests for storm triage and recommendations (FR-SG-09, FR-STM-01..02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from backend.app.storm import (
    GENERATOR_ACTION,
    UPS_ACTION,
    StormWindow,
    last_storm_window,
    storm_recommendations,
    storm_triage,
)

T0 = datetime(2026, 1, 5, 14, 0, 0, tzinfo=UTC)


def _surge(asset_id: str, ts: datetime, dose: float) -> SimpleNamespace:
    return SimpleNamespace(asset_id=asset_id, ts=ts, dose_increment=dose)


def _spd(asset_id: str, pct: float | None) -> SimpleNamespace:
    return SimpleNamespace(asset_id=asset_id, spd_consumed_pct=pct)


# -- last_storm_window ------------------------------------------------------


def test_no_strikes_gives_no_window() -> None:
    """No strike ever recorded: there is no storm to report."""
    assert last_storm_window([], 60) is None


def test_single_strike_window_is_a_point() -> None:
    window = last_storm_window([T0], 60)
    assert window is not None
    assert window.start == window.end == T0


def test_gap_longer_than_quiet_starts_a_new_window() -> None:
    """A gap beyond the quiet window splits the run; the latest storm wins."""
    strikes = [T0, T0 + timedelta(minutes=5), T0 + timedelta(hours=3)]
    window = last_storm_window(strikes, 60)
    assert window is not None
    assert window.start == T0 + timedelta(hours=3)
    assert window.end == T0 + timedelta(hours=3)


def test_gap_shorter_than_quiet_keeps_one_window() -> None:
    strikes = [T0, T0 + timedelta(minutes=30), T0 + timedelta(minutes=55)]
    window = last_storm_window(strikes, 60)
    assert window is not None
    assert window.start == T0
    assert window.end == T0 + timedelta(minutes=55)


def test_unsorted_strikes_are_ordered_first() -> None:
    """Input order must not matter."""
    strikes = [T0 + timedelta(minutes=40), T0, T0 + timedelta(minutes=10)]
    window = last_storm_window(strikes, 60)
    assert window is not None
    assert window.start == T0


def test_aware_and_naive_strikes_mix_without_error() -> None:
    strikes = [T0, T0.replace(tzinfo=None) + timedelta(minutes=10)]
    window = last_storm_window(strikes, 60)
    assert window is not None


def test_quiet_minutes_comes_from_the_argument() -> None:
    """A short quiet window splits storms that a long one would merge."""
    strikes = [T0, T0 + timedelta(minutes=20)]
    merged = last_storm_window(strikes, 60)
    split = last_storm_window(strikes, 10)
    assert merged is not None and split is not None
    assert merged.start == T0
    assert split.start == T0 + timedelta(minutes=20)


# -- storm_triage -----------------------------------------------------------


def test_no_window_gives_empty_triage() -> None:
    assert storm_triage([_surge("CH-1", T0, 5.0)], None) == []


def test_triage_ranks_by_dose_descending() -> None:
    """AT-05: the asset that absorbed the most dose is first."""
    window = StormWindow(start=T0, end=T0 + timedelta(hours=2))
    rows = [
        _surge("CH-1", T0 + timedelta(minutes=10), 4.0),
        _surge("PU-1", T0 + timedelta(minutes=20), 9.0),
        _surge("CH-1", T0 + timedelta(minutes=30), 4.0),
    ]
    ranked = storm_triage(rows, window)
    assert [entry["asset_id"] for entry in ranked] == ["PU-1", "CH-1"]
    assert ranked[0]["dose"] == pytest.approx(9.0)
    assert ranked[1]["dose"] == pytest.approx(8.0)


def test_triage_ignores_rows_outside_the_window() -> None:
    """A surge before the storm must not inflate the ranking."""
    window = StormWindow(start=T0, end=T0 + timedelta(hours=1))
    rows = [
        _surge("CH-1", T0 - timedelta(minutes=1), 100.0),
        _surge("CH-1", T0 + timedelta(minutes=5), 2.0),
        _surge("PU-1", T0 + timedelta(hours=2), 50.0),
    ]
    ranked = storm_triage(rows, window)
    assert ranked == [{"asset_id": "CH-1", "dose": pytest.approx(2.0)}]


def test_triage_skips_zero_dose_rows() -> None:
    """MOTOR_STARTUP and UNKNOWN rows carry no dose and must not create an entry."""
    window = StormWindow(start=T0, end=T0 + timedelta(hours=1))
    rows = [_surge("CH-1", T0, 0.0), _surge("PU-2", T0, 3.0)]
    ranked = storm_triage(rows, window)
    assert [entry["asset_id"] for entry in ranked] == ["PU-2"]


def test_triage_is_deterministic_on_ties() -> None:
    """Equal doses fall back to asset id so the order never flaps."""
    window = StormWindow(start=T0, end=T0 + timedelta(hours=1))
    rows = [_surge("PU-2", T0, 5.0), _surge("CH-1", T0, 5.0)]
    assert [entry["asset_id"] for entry in storm_triage(rows, window)] == ["CH-1", "PU-2"]


def test_triage_handles_missing_dose_attribute() -> None:
    window = StormWindow(start=T0, end=T0 + timedelta(hours=1))
    rows = [SimpleNamespace(asset_id="CH-1", ts=T0)]
    assert storm_triage(rows, window) == []


# -- storm_recommendations --------------------------------------------------


def _forecast(minutes: float | None) -> dict[str, Any]:
    return {
        "next_storm_start": (T0 + timedelta(minutes=minutes or 0)).isoformat(),
        "next_storm_end": (T0 + timedelta(minutes=(minutes or 0) + 120)).isoformat(),
        "minutes_until": minutes,
        "simulated": True,
    }


def test_no_forecast_means_no_actions(app_config: Any) -> None:
    assert storm_recommendations(None, [], app_config) == []
    assert storm_recommendations({}, [], app_config) == []


def test_unavailable_forecast_means_no_actions(app_config: Any) -> None:
    assert storm_recommendations({"forecast_unavailable": True}, [], app_config) == []


def test_storm_inside_lead_time_gives_both_base_actions(app_config: Any) -> None:
    """FR-STM-01: UPS and generators inside forecast_lead_minutes."""
    lead = app_config.storm_mode.forecast_lead_minutes
    actions = storm_recommendations(_forecast(lead - 5), [], app_config)
    assert UPS_ACTION in actions
    assert GENERATOR_ACTION in actions


def test_storm_outside_lead_time_gives_nothing(app_config: Any) -> None:
    """Too early to act: no banner noise days ahead of the storm."""
    lead = app_config.storm_mode.forecast_lead_minutes
    assert storm_recommendations(_forecast(lead + 30), [], app_config) == []


def test_storm_already_started_gives_nothing(app_config: Any) -> None:
    """Precautions are pre-storm actions; negative minutes_until is not actionable."""
    assert storm_recommendations(_forecast(-10), [], app_config) == []


def test_spds_at_or_above_warning_are_named(app_config: Any) -> None:
    """FR-STM-02: each SPD at or above spd_warning_pct is called out by id and pct."""
    warn = app_config.surge.spd_warning_pct
    rows = [_spd("SPD-1", warn + 5), _spd("SPD-2", warn), _spd("SPD-3", warn - 1)]
    actions = storm_recommendations(_forecast(5), rows, app_config)
    assert any("SPD-1" in action for action in actions)
    assert any("SPD-2" in action for action in actions)
    assert not any("SPD-3" in action for action in actions)


def test_recommendation_text_includes_the_percentage(app_config: Any) -> None:
    warn = app_config.surge.spd_warning_pct
    rows = [_spd("SPD-1", warn + 12.4)]
    actions = storm_recommendations(_forecast(5), rows, app_config)
    assert f"Check SPD-1 ({warn + 12.4:.0f}% used)" in actions


def test_spd_without_consumption_value_is_skipped(app_config: Any) -> None:
    rows = [_spd("SPD-1", None)]
    actions = storm_recommendations(_forecast(5), rows, app_config)
    assert actions == [UPS_ACTION, GENERATOR_ACTION]


def test_malformed_minutes_until_is_ignored(app_config: Any) -> None:
    """A garbage forecast field must not raise; it yields no action."""
    assert storm_recommendations({"minutes_until": "soon"}, [], app_config) == []
    assert storm_recommendations({"minutes_until": None}, [], app_config) == []
