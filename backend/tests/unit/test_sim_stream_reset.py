"""FR-SIM-10: a reset must not leave an open stream client reading a stale cursor.

Regression test for the defect where ``POST /reset`` cleared the backlog and
restarted tick indices from zero while ``/stream`` kept the cursor it captured
at connect time. ``pending()`` then never matched a newer tick again, so the
simulator kept the socket open and sent nothing — and because nothing closed,
the edge saw no disconnect and never reconnected. The dashboard silently went
dead after a demo reset.

These tests drive the same cursor rule the endpoint uses (``_next_cursor``)
rather than a live socket, because a socket test would simply hang on
regression instead of failing.
"""

from __future__ import annotations

from datetime import timedelta

from backend.sim.main import _next_cursor
from backend.sim.streamer import SimEngine


def _advance_hours(engine: SimEngine, hours: float) -> None:
    """Fill the backlog up to ``hours`` after the run's start."""
    engine.advance_to(engine.generator.start_ts + timedelta(hours=hours))


def test_a_fresh_cursor_survives_a_reset(engine: SimEngine) -> None:
    """With an empty backlog the cursor is already -2, so nothing to repair."""
    sent_tick = engine.buffered_tick - 1
    assert sent_tick == -2

    engine.reset()
    _advance_hours(engine, 3)

    assert _next_cursor(engine, sent_tick) == sent_tick
    assert engine.pending(_next_cursor(engine, sent_tick)) != []


def test_a_stale_cursor_resyncs_after_a_reset(engine: SimEngine) -> None:
    """The defect: a cursor captured before the reset must not be reused."""
    _advance_hours(engine, 5)
    sent_tick = engine.buffered_tick
    assert sent_tick >= 0, "the backlog must be non-empty before the reset"

    engine.reset()

    # The restarted indices are all behind the old cursor, so a client that
    # keeps it receives nothing ever again.
    assert engine.buffered_tick == -1
    assert engine.pending(sent_tick) == []

    _advance_hours(engine, 3)
    assert engine.pending(sent_tick) == [], "the stale cursor is still dead"

    repaired = _next_cursor(engine, sent_tick)
    assert repaired == engine.buffered_tick - 1
    assert engine.pending(repaired) != [], "the stream must deliver again after a reset"


def test_normal_playback_never_resyncs(engine: SimEngine) -> None:
    """The guard must not fire while the backlog only grows."""
    _advance_hours(engine, 4)
    sent_tick = engine.buffered_tick

    _advance_hours(engine, 8)
    assert engine.buffered_tick > sent_tick
    assert _next_cursor(engine, sent_tick) == sent_tick
    assert engine.pending(sent_tick) != []
