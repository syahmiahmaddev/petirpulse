"""Storm triage and recommendations, pure functions (FR-SG-09, FR-STM-01, FR-STM-02).

Everything here is a pure function of its arguments: no database session, no
HTTP, no LLM, no module-level state. The routers load rows and call these, which
keeps the maths unit-testable and keeps business logic out of the routers
(AI_CODING_RULES §6). Every threshold comes from config (TR-ARC-06).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from backend.app.config import AppConfig

UPS_ACTION = "Switch servers to UPS"
GENERATOR_ACTION = "Prepare generators"


@dataclass(frozen=True)
class StormWindow:
    """Inclusive time window of one storm, first strike to last, in aware UTC."""

    start: datetime
    end: datetime


def as_utc(ts: datetime) -> datetime:
    """Return ``ts`` as a timezone-aware UTC datetime (TR-DAT-06).

    SQLite hands back naive datetimes even for ``DateTime(timezone=True)``
    columns, while everything this module builds is aware. Comparing the two
    raises ``TypeError``, and silently stripping tzinfo would compare instants
    from different zones. Naive input is therefore *assumed* UTC — the storage
    convention — and converted, never dropped.
    """
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def last_storm_window(
    strike_times: Iterable[datetime], quiet_minutes: int
) -> StormWindow | None:
    """Window of the most recent storm (FR-SG-09, TDD 4.4).

    A storm is a run of strikes where each gap is shorter than
    ``quiet_minutes``. The window starts at the first strike of that run and ends
    at the last strike; ``None`` when there are no strikes at all.
    """
    ordered = sorted(as_utc(ts) for ts in strike_times)
    if not ordered:
        return None

    quiet = timedelta(minutes=quiet_minutes)
    start = ordered[0]
    previous = ordered[0]
    for current in ordered[1:]:
        if current - previous > quiet:
            # A gap longer than the quiet window ends the previous storm.
            start = current
        previous = current
    return StormWindow(start=start, end=previous)


def storm_triage(
    surge_rows: Sequence[Any], window: StormWindow | None
) -> list[dict[str, Any]]:
    """Assets ranked by dose absorbed inside the storm window (FR-SG-09, AT-05).

    ``surge_rows`` are ``SurgeEventModel`` rows; each contributes its stored
    ``dose_increment``. Only LIGHTNING_SURGE rows carry dose, but the sum is
    taken over whatever the row reports, so MOTOR_STARTUP and UNKNOWN rows
    (dose 0.0) are harmless. Returns the highest total first.

    Rows may be ORM objects or plain SQLAlchemy ``Row`` tuples from a column
    select; both expose the attributes by name. Both sides of the comparison go
    through :func:`as_utc`, so a naive timestamp from SQLite is still placed
    correctly against the aware window.
    """
    if window is None:
        return []

    start, end = as_utc(window.start), as_utc(window.end)
    totals: dict[str, float] = {}
    for row in surge_rows:
        ts = as_utc(row.ts)
        if not (start <= ts <= end):
            continue
        increment = float(getattr(row, "dose_increment", 0.0) or 0.0)
        if increment <= 0.0:
            continue
        asset_id = str(row.asset_id)
        totals[asset_id] = totals.get(asset_id, 0.0) + increment

    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return [{"asset_id": asset_id, "dose": dose} for asset_id, dose in ranked]


def storm_recommendations(
    forecast: dict[str, Any] | None, spd_rows: Sequence[Any], cfg: AppConfig
) -> list[str]:
    """Rule-table precautions when a storm is imminent (FR-STM-01, FR-STM-02).

    ``forecast`` is the simulator's ``/forecast`` payload. Nothing is recommended
    when there is no forecast, when it is marked unavailable, when the storm is
    further away than ``storm_mode.forecast_lead_minutes``, or when it has already
    started — precautions are pre-storm actions, and sending them mid-storm would
    be advice nobody can act on.
    """
    if not forecast or forecast.get("forecast_unavailable"):
        return []
    minutes_until = forecast.get("minutes_until")
    if minutes_until is None:
        return []
    try:
        remaining = float(minutes_until)
    except (TypeError, ValueError):
        return []
    lead = float(cfg.storm_mode.forecast_lead_minutes)
    if remaining < 0 or remaining > lead:
        return []

    actions = [UPS_ACTION, GENERATOR_ACTION]
    for row in spd_rows:
        pct = getattr(row, "spd_consumed_pct", None)
        if pct is None:
            continue
        if float(pct) >= float(cfg.surge.spd_warning_pct):
            actions.append(f"Check {row.asset_id} ({float(pct):.0f}% used)")
    return actions


__all__ = [
    "GENERATOR_ACTION",
    "UPS_ACTION",
    "StormWindow",
    "as_utc",
    "last_storm_window",
    "storm_recommendations",
    "storm_triage",
]
