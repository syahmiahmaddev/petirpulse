"""Storm tracking unit tests (FR-SG-07, FR-SG-09, AT-05 data source).

The tracker takes every timestamp as an argument, so these tests never sleep and
never depend on wall time (TR-QA-02).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shared.schemas.messages_v1 import RawSurgeEvent, Strike

from backend.edge.dose import dose_increment
from backend.edge.storm_tracker import StormSummary, StormTracker
from backend.edge.surge import LIGHTNING_SURGE, MOTOR_STARTUP, UNKNOWN, SurgeClassification

T0 = datetime(2026, 1, 5, 14, 0, 0, tzinfo=UTC)


def _strike(seconds: float = 0.0, strike_id: str = "STR-1", at: datetime | None = None) -> Strike:
    return Strike(
        strike_id=strike_id,
        ts=at if at is not None else T0 + timedelta(seconds=seconds),
        lat=3.14,
        lon=101.69,
        strength_ka=-30.0,
        distance_km=1.5,
    )


def _event(asset_id: str = "CH-1", peak_v: float = 2000.0) -> RawSurgeEvent:
    return RawSurgeEvent(
        event_id=f"SRG-{asset_id}",
        asset_id=asset_id,
        ts=T0,
        peak_v=peak_v,
        rise_us=8.0,
        duration_us=100.0,
        energy_j=320.0,
    )


def _lightning() -> SurgeClassification:
    return SurgeClassification(cls=LIGHTNING_SURGE, matched_strike_id="STR-1", reasons=["matched"])


def _quiet_minutes(app_config: Any) -> int:
    return int(app_config.surge.storm_end_quiet_minutes)


def test_no_storm_before_the_first_strike(app_config: Any) -> None:
    """FR-SG-07: quiet weather is not a storm."""
    tracker = StormTracker(cfg=app_config)
    assert tracker.is_active is False
    assert tracker.tick(T0 + timedelta(days=1)) is None
    assert tracker.active_summary() is None


def test_first_strike_opens_a_storm(app_config: Any) -> None:
    tracker = StormTracker(cfg=app_config)
    summary = tracker.feed_strike(_strike())
    assert tracker.is_active is True
    assert summary.strike_count == 1
    assert summary.started_at == T0
    assert summary.storm_id


def test_storm_stays_open_while_strikes_keep_coming(app_config: Any) -> None:
    """FR-SG-07: the quiet window restarts with every new strike."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike(0))
    gap = timedelta(minutes=_quiet_minutes(app_config) - 5)
    tracker.feed_strike(_strike(gap.total_seconds(), "STR-2"))
    assert tracker.tick(T0 + gap + timedelta(minutes=1)) is None
    assert tracker.is_active is True
    assert tracker.active_summary().strike_count == 2  # type: ignore[union-attr]


def test_storm_ends_after_the_quiet_window(app_config: Any) -> None:
    """FR-SG-07: storm_end_quiet_minutes with no strike closes the storm."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike())
    quiet = timedelta(minutes=_quiet_minutes(app_config))

    assert tracker.tick(T0 + quiet - timedelta(seconds=1)) is None
    finished = tracker.tick(T0 + quiet)
    assert isinstance(finished, StormSummary)
    assert tracker.is_active is False
    assert tracker.completed() == [finished]


def test_summary_accumulates_dose_per_asset(app_config: Any) -> None:
    """FR-SG-09: the post-storm summary reports what each asset absorbed."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike())
    tracker.feed_surge(_event("CH-1"), _lightning())
    tracker.feed_surge(_event("CH-1"), _lightning())
    tracker.feed_surge(_event("PU-2"), _lightning())

    summary = tracker.active_summary()
    assert summary is not None
    one = dose_increment(_event("CH-1"), app_config)
    assert summary.dose_by_asset["CH-1"] == pytest.approx(2 * one)
    assert summary.dose_by_asset["PU-2"] == pytest.approx(one)
    assert summary.total_dose == pytest.approx(3 * one)
    assert summary.surge_count == 3


def test_startup_and_unknown_never_enter_the_storm_dose(app_config: Any) -> None:
    """FR-SG-02 / FR-SG-03: only lightning surges add dose during a storm."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike())
    tracker.feed_surge(_event("CH-1"), SurgeClassification(cls=MOTOR_STARTUP, reasons=["start"]))
    tracker.feed_surge(_event("CH-1"), SurgeClassification(cls=UNKNOWN, reasons=["far strike"]))
    summary = tracker.active_summary()
    assert summary is not None
    assert summary.dose_by_asset == {}
    assert summary.surge_count == 0


def test_surge_without_a_storm_is_ignored(app_config: Any) -> None:
    """Dose outside a storm still counts elsewhere; the storm summary stays clean."""
    tracker = StormTracker(cfg=app_config)
    assert tracker.feed_surge(_event(), _lightning()) is None
    assert tracker.active_summary() is None


def test_ranked_assets_orders_by_dose(app_config: Any) -> None:
    """AT-05: triage order is the highest absorbed dose first."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike())
    tracker.feed_surge(_event("CH-1", peak_v=3000.0), _lightning())
    tracker.feed_surge(_event("PU-1", peak_v=1200.0), _lightning())
    summary = tracker.active_summary()
    assert summary is not None
    ranked = [asset for asset, _dose in summary.ranked_assets()]
    assert ranked == ["CH-1", "PU-1"]


def test_two_storms_are_tracked_separately(app_config: Any) -> None:
    """A second storm gets its own id and its own dose summary."""
    tracker = StormTracker(cfg=app_config)
    quiet = timedelta(minutes=_quiet_minutes(app_config))

    tracker.feed_strike(_strike())
    tracker.feed_surge(_event("CH-1"), _lightning())
    first = tracker.tick(T0 + quiet)
    assert first is not None

    later = T0 + quiet + timedelta(hours=6)
    second_summary = tracker.feed_strike(_strike(strike_id="STR-9", at=later))
    assert second_summary.storm_id != first.storm_id
    assert second_summary.dose_by_asset == {}

    tracker.feed_surge(_event("PU-2"), _lightning())
    closed = tracker.tick(later + quiet)
    assert closed is not None
    assert closed.storm_id == second_summary.storm_id
    assert list(closed.dose_by_asset) == ["PU-2"]
    assert len(tracker.completed()) == 2


def test_quiet_window_comes_from_config(app_config: Any) -> None:
    """TR-ARC-06: shortening the config window ends the storm earlier."""
    tuned = app_config.model_copy(deep=True)
    tuned.surge.storm_end_quiet_minutes = 10

    tracker = StormTracker(cfg=tuned)
    tracker.feed_strike(_strike())
    assert tracker.tick(T0 + timedelta(minutes=10)) is not None


def test_active_summary_snapshot_isolated_after_close(app_config: Any) -> None:
    """A closed storm keeps the dose it had; later surges cannot change it."""
    tracker = StormTracker(cfg=app_config)
    tracker.feed_strike(_strike())
    tracker.feed_surge(_event("CH-1"), _lightning())
    closed = tracker.tick(T0 + timedelta(minutes=_quiet_minutes(app_config)))
    assert closed is not None
    before = dict(closed.dose_by_asset)
    tracker.feed_surge(_event("CH-1"), _lightning())  # no storm active -> ignored
    assert closed.dose_by_asset == before


def test_surge_extends_the_quiet_window(app_config: Any) -> None:
    """A late surge still belongs to the storm, so it cannot close underneath it."""
    tracker = StormTracker(cfg=app_config)
    quiet = timedelta(minutes=_quiet_minutes(app_config))
    tracker.feed_strike(_strike())

    # A surge arriving just before the window expires pushes the close-out later.
    late = T0 + quiet - timedelta(minutes=1)
    tracker.feed_surge(_event("CH-1"), _lightning(), now=late)
    assert tracker.tick(T0 + quiet) is None
    assert tracker.active_summary() is not None
    assert tracker.tick(late + quiet) is not None
