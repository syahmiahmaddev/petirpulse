"""Simulated wall clock (FR-SIM-07, FR-SIM-08).

Pure state machine: no sleeping, no threads. ``backend.sim.streamer`` advances it,
so every clock operation is unit-testable without a running service. Time is kept
in UTC (TR-DAT-06).

``speed`` is in simulated hours per wall-clock second; the default comes from
``simulation.default_speed_hours_per_second`` in config/config.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

VALID_ACTIONS = frozenset({"play", "pause", "speed", "fast_forward", "reset"})
MAX_SPEED = 720.0  # 30 simulated days per wall second; sanity bound, not a tuning value


@dataclass
class SimClock:
    """A pausable, speed-adjustable simulated clock."""

    start_ts: datetime
    speed: float = 1.0
    playing: bool = True
    current: datetime | None = None

    def __post_init__(self) -> None:
        if self.current is None:
            self.current = self.start_ts
        self._validate_speed(self.speed)

    # -- controls ------------------------------------------------------------

    def play(self) -> None:
        self.playing = True

    def pause(self) -> None:
        self.playing = False

    def set_speed(self, speed: float) -> None:
        self._validate_speed(speed)
        self.speed = float(speed)

    def fast_forward(self, days: float) -> datetime:
        """Jump forward by ``days`` simulated days (FR-SIM-07 includes +14)."""
        if days < 0:
            raise ValueError("fast_forward days must be >= 0")
        assert self.current is not None
        self.current = self.current + timedelta(days=float(days))
        return self.current

    def reset(self, start_ts: datetime | None = None, speed: float | None = None) -> None:
        self.current = start_ts or self.start_ts
        if speed is not None:
            self._validate_speed(speed)
            self.speed = float(speed)
        self.playing = True

    def advance(self, wall_seconds: float) -> datetime:
        """Advance by wall time at the current speed and return the new instant."""
        assert self.current is not None
        if self.playing and wall_seconds > 0:
            self.current = self.current + timedelta(hours=wall_seconds * self.speed)
        return self.current

    def apply(self, action: str, *, speed: float | None = None, days: float | None = None) -> None:
        """Apply one API clock action (FR-SIM-08)."""
        if action not in VALID_ACTIONS:
            raise ValueError(f"unknown clock action {action!r}")
        if action == "play":
            self.play()
        elif action == "pause":
            self.pause()
        elif action == "speed":
            if speed is None:
                raise ValueError("speed action needs a speed value")
            self.set_speed(speed)
        elif action == "fast_forward":
            self.fast_forward(days if days is not None else 14.0)
        elif action == "reset":
            self.reset(speed=speed)

    # -- read-only -----------------------------------------------------------

    @property
    def now(self) -> datetime:
        assert self.current is not None
        return self.current

    def snapshot(self) -> dict[str, object]:
        return {
            "now": self.now.isoformat(),
            "speed_hours_per_second": self.speed,
            "playing": self.playing,
        }

    @staticmethod
    def _validate_speed(speed: float) -> None:
        if not (0 < float(speed) <= MAX_SPEED):
            raise ValueError(f"speed must be in (0, {MAX_SPEED}] simulated hours per second")


def utc_now() -> datetime:
    return datetime.now(UTC)


__all__ = ["MAX_SPEED", "SimClock", "utc_now"]
