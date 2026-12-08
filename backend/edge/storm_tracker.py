"""Storm tracking and post-storm dose summary at the edge (FR-SG-07, FR-SG-09).

A storm opens with the first strike after quiet weather and closes once
``storm_end_quiet_minutes`` (config) pass with no further strike. Closing a storm
produces a :class:`StormSummary` with the dose each asset absorbed during it, so
the post-storm triage panel has data as soon as the storm is over (AT-05).

The tracker is a small state machine with explicit ``feed_*`` inputs and no
implicit clock: callers pass the timestamp, so tests never sleep. No LLM, no
network, no database (TR-AI-01, TR-ARC-02).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from shared.schemas.messages_v1 import RawSurgeEvent, Strike

from backend.app.config import AppConfig
from backend.edge.dose import dose_increment
from backend.edge.surge import LIGHTNING_SURGE, SurgeClassification, as_utc


@dataclass
class StormSummary:
    """Dose absorbed between the first and the last strike of one storm (FR-SG-09)."""

    storm_id: str
    started_at: datetime
    ended_at: datetime
    strike_count: int
    dose_by_asset: dict[str, float] = field(default_factory=dict)
    surge_count: int = 0

    @property
    def total_dose(self) -> float:
        return sum(self.dose_by_asset.values())

    def ranked_assets(self) -> list[tuple[str, float]]:
        """Assets ordered by dose, highest first — the post-storm triage order."""
        return sorted(self.dose_by_asset.items(), key=lambda item: item[1], reverse=True)


@dataclass
class StormTracker:
    """Detect storms from strikes and accumulate dose while one is active (FR-SG-07).

    Usage from the edge loop::

        tracker.feed_strike(strike)
        summary = tracker.feed_surge(event, classification, now)
        finished = tracker.tick(now)          # returns summaries that just closed
        open_summary = tracker.active_summary()
    """

    cfg: AppConfig
    active: StormSummary | None = None
    # Private state kept out of __init__ so callers cannot desynchronise it.
    _last_event_at: datetime | None = field(default=None, init=False, repr=False)
    _storm_seq: int = field(default=0, init=False, repr=False)
    closed: list[StormSummary] = field(default_factory=list, init=False, repr=False)

    @property
    def quiet_window(self) -> timedelta:
        return timedelta(minutes=self.cfg.surge.storm_end_quiet_minutes)

    @property
    def is_active(self) -> bool:
        return self.active is not None

    # -- inputs --------------------------------------------------------------

    def feed_strike(self, strike: Strike) -> StormSummary:
        """Register a strike; opens a storm when none is active (FR-SG-07)."""
        ts = as_utc(strike.ts)
        if self.active is None:
            self._storm_seq += 1
            self.active = StormSummary(
                storm_id=f"STORM-{self._storm_seq:03d}",
                started_at=ts,
                ended_at=ts,
                strike_count=0,
            )
        self.active.strike_count += 1
        self.active.ended_at = max(self.active.ended_at, ts)
        self._last_event_at = max(self._last_event_at or ts, ts)
        return self.active

    def feed_surge(
        self,
        event: RawSurgeEvent,
        classification: SurgeClassification,
        now: datetime | None = None,
    ) -> StormSummary | None:
        """Add a lightning surge's dose to the active storm, if any (FR-SG-04).

        Returns the storm the dose was booked to, or ``None`` when no storm is
        active or the event does not dose (MOTOR_STARTUP, UNKNOWN).
        """
        if self.active is None or classification.cls != LIGHTNING_SURGE:
            return None
        if now is not None:
            # A surge is evidence the cell is still overhead: extend the storm so
            # it cannot close in the middle of the event sequence it belongs to.
            moment = as_utc(now)
            self.active.ended_at = max(self.active.ended_at, moment)
            self._last_event_at = max(self._last_event_at or moment, moment)
        self.active.surge_count += 1
        increment = dose_increment(event, self.cfg)
        previous = self.active.dose_by_asset.get(event.asset_id, 0.0)
        self.active.dose_by_asset[event.asset_id] = previous + increment
        return self.active

    # -- clock ---------------------------------------------------------------

    def is_quiet(self, now: datetime) -> bool:
        """True when the quiet window elapsed since the last storm activity (FR-SG-07)."""
        if self._last_event_at is None:
            return False
        return as_utc(now) - self._last_event_at >= self.quiet_window

    def tick(self, now: datetime) -> StormSummary | None:
        """Close the storm if it has been quiet long enough; return its summary."""
        if self.active is None or not self.is_quiet(now):
            return None
        finished = self.active
        self.closed.append(finished)
        self.active = None
        self._last_event_at = None
        return finished

    # -- queries -------------------------------------------------------------

    def active_summary(self) -> StormSummary | None:
        """Snapshot of the running storm, for the live storm panel."""
        return self.active

    def completed(self) -> list[StormSummary]:
        """Every storm closed so far, in order."""
        return list(self.closed)


__all__ = ["StormSummary", "StormTracker"]
