"""FR-SIM-07: the simulated clock (play, pause, speed, fast-forward incl. +14, reset)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from backend.sim.clock import MAX_SPEED, SimClock

START = datetime(2026, 1, 5, tzinfo=UTC)


def test_play_pause_freezes_time() -> None:
    clock = SimClock(start_ts=START, speed=1.0)
    clock.advance(3.0)
    assert clock.now == START.replace(hour=3)
    clock.pause()
    clock.advance(10.0)
    assert clock.now == START.replace(hour=3)
    clock.play()
    clock.advance(2.0)
    assert clock.now == START.replace(hour=5)


def test_speed_scales_advance() -> None:
    clock = SimClock(start_ts=START, speed=24.0)
    clock.advance(1.0)
    assert clock.now == START.replace(day=6)


def test_fast_forward_fourteen_days() -> None:
    """FR-SIM-07 explicitly includes +14 days (AT-06)."""
    clock = SimClock(start_ts=START)
    clock.fast_forward(14)
    assert (clock.now - START).days == 14


def test_fast_forward_is_additive_and_rejects_negative() -> None:
    clock = SimClock(start_ts=START)
    clock.fast_forward(2)
    clock.fast_forward(14)
    assert (clock.now - START).days == 16
    with pytest.raises(ValueError):
        clock.fast_forward(-1)


def test_reset_returns_to_start() -> None:
    clock = SimClock(start_ts=START, speed=6.0)
    clock.fast_forward(5)
    clock.pause()
    clock.reset(speed=1.0)
    assert clock.now == START
    assert clock.speed == 1.0
    assert clock.playing is True


def test_apply_validates_actions_and_bounds() -> None:
    clock = SimClock(start_ts=START)
    clock.apply("speed", speed=12.0)
    assert clock.speed == 12.0
    with pytest.raises(ValueError):
        clock.apply("warp")
    with pytest.raises(ValueError):
        clock.apply("speed", speed=MAX_SPEED * 10)


def test_engine_fast_forward_produces_no_new_ticks_while_paused(engine) -> None:
    engine.clock.pause()
    engine.advance_to(START.replace(hour=6))
    produced = engine.advance_to(engine.clock.now)
    assert produced == []


def test_state_reports_clock_and_progress(engine) -> None:
    engine.clock.fast_forward(14)
    state = engine.state()
    assert state["clock"]["day"] >= 14
    assert 0 <= state["clock"]["progress_pct"] <= 100
    assert state["scenario"]["active"] is False
