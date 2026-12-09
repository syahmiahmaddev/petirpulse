"""Storm API: post-storm triage and pre-storm recommendations (FR-SG-09, FR-STM-01..02).

Thin routers only: rows are loaded here, the maths lives in ``backend.app.storm``
(AI_CODING_RULES §6). The simulator is reached over HTTP with a short timeout, so
a dead simulator degrades to ``forecast_unavailable`` instead of hanging the core
API (TR-ARC-03: processes talk only through documented interfaces).

Every datetime crossing this boundary goes through ``backend.app.storm.as_utc``
before it is compared or serialised: SQLite returns naive values for
``DateTime(timezone=True)`` columns, and mixing those with aware ones raises
``TypeError`` (TR-DAT-06).
"""

from __future__ import annotations

import math
import os
from datetime import timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.models import DoseState, StrikeModel, SurgeEventModel
from backend.app.storm import (
    StormWindow,
    as_utc,
    last_storm_window,
    storm_recommendations,
    storm_triage,
)

router = APIRouter(prefix="/api/storm", tags=["storm"])

FORECAST_TIMEOUT_S = 2.0

# SQLite stores datetimes as naive strings, so an SQL bound built from an aware
# window can silently miss the very rows it should match. The query is therefore
# deliberately generous and the exact window is applied again in Python.
WINDOW_SLACK = timedelta(minutes=1)

# FR-SG-08 / FR-SG-07 history bounds. The default is what the UI asks for; the
# ceiling stops a browser (or a script) from pulling the whole table at once.
SURGE_HISTORY_DEFAULT_LIMIT = 50
SURGE_HISTORY_MAX_LIMIT = 500

# Every class the classifier can emit, in the order the UI lists them. A count is
# always reported for all three, so the panel never has to guess at a missing key.
SURGE_CLASSES: tuple[str, ...] = ("LIGHTNING_SURGE", "MOTOR_STARTUP", "UNKNOWN")

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]
# Both are ``Query`` annotations rather than bare defaults: a bare ``str | None =
# None`` after a Depends parameter is fine, but ``Annotated`` keeps the parameter
# documentation and validation in one place (AI_CODING_RULES §4, ruff B008).
AssetFilterDep = Annotated[
    str | None,
    Query(description="Only surges for this exact asset id."),
]
LimitDep = Annotated[
    int,
    Query(
        ge=1,
        le=SURGE_HISTORY_MAX_LIMIT,
        description="Rows to return, newest first.",
    ),
]


def sim_base_url() -> str:
    """Simulator base URL from the environment, falling back to config (TR-ARC-06)."""
    return os.getenv("SIM_URL") or load_config().env.sim_url


def get_http_client() -> httpx.Client:
    """Client factory, overridable in tests with an ``httpx.MockTransport``."""
    return httpx.Client(timeout=FORECAST_TIMEOUT_S)


HttpClientDep = Annotated[httpx.Client, Depends(get_http_client)]


@router.get("/triage")
def triage(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """Assets ranked by dose absorbed in the last storm (AT-05).

    Returns an empty ranking with ``window: null`` when no strike was ever
    recorded, rather than inventing a window.
    """
    statement = select(StrikeModel.ts).order_by(StrikeModel.ts)
    # A single-column select yields plain datetimes, which is all the pure
    # window function needs — no strike rows are loaded into memory.
    strike_times = list(session.scalars(statement))
    window = last_storm_window(strike_times, cfg.surge.storm_end_quiet_minutes)
    if window is None:
        return {"window": None, "storm": None, "assets": []}

    start, end = as_utc(window.start), as_utc(window.end)
    # FR-SG-09: a storm only ends after storm_end_quiet_minutes without strikes,
    # so surges that arrive after the last strike but inside that quiet period
    # still belong to this storm's dose.
    dose_end = end + timedelta(minutes=cfg.surge.storm_end_quiet_minutes)
    in_window = select(SurgeEventModel).where(
        SurgeEventModel.ts >= start - WINDOW_SLACK,
        SurgeEventModel.ts <= dose_end + WINDOW_SLACK,
    )
    candidates = list(session.scalars(in_window))
    # Second pass on aware values: the SQL filter cannot be trusted to have the
    # same notion of the boundary that last_storm_window used.
    ranked = storm_triage(candidates, StormWindow(start=start, end=dose_end))
    storm = {"start": start.isoformat(), "end": end.isoformat()}
    window_bounds = {"start": start.isoformat(), "end": dose_end.isoformat()}
    return {"window": window_bounds, "storm": storm, "assets": ranked}


@router.get("/recommendations")
def recommendations(
    http_client: HttpClientDep, session: SessionDep, cfg: ConfigDep
) -> dict[str, Any]:
    """Pre-storm precautions from the simulator forecast (FR-STM-01, FR-STM-02).

    A simulator that is down or slow yields an empty action list plus
    ``forecast_unavailable: true``; the browser shows a label instead of a
    silently empty panel (FR-UI-08, feature-honesty rule).
    """
    try:
        response = http_client.get(f"{sim_base_url()}/forecast")
        response.raise_for_status()
        forecast = response.json()
    except (httpx.HTTPError, ValueError):
        return {"forecast_unavailable": True, "actions": [], "forecast": None}

    # Column select + ``session.execute``: plain rows, no ORM identity map.
    statement = (
        select(DoseState.asset_id, DoseState.spd_consumed_pct)
        .where(DoseState.spd_consumed_pct.is_not(None))
        .order_by(DoseState.asset_id)
    )
    spd_rows = list(session.execute(statement))
    actions = storm_recommendations(forecast, spd_rows, cfg)
    return {
        "forecast_unavailable": False,
        "actions": actions,
        "forecast": forecast,
    }


KM_PER_DEG_LAT = 111.0


@router.get("/strikes")
def strike_map(
    session: SessionDep,
    cfg: ConfigDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    """Recent strikes placed around the building, for the storm map (FR-STM-03).

    ``east_km`` and ``north_km`` are offsets from ``storm_mode.site_lat/lon`` on
    a flat-earth approximation, which is accurate to well under a percent at the
    few-kilometre scale the map shows. Newest first.
    """
    site_lat = cfg.storm_mode.site_lat
    site_lon = cfg.storm_mode.site_lon
    km_per_deg_lon = KM_PER_DEG_LAT * math.cos(math.radians(site_lat))
    rows = list(
        session.scalars(
            select(StrikeModel).order_by(StrikeModel.ts.desc(), StrikeModel.id.desc()).limit(limit)
        )
    )
    return {
        "site": {"lat": site_lat, "lon": site_lon},
        "correlation_radius_km": cfg.surge.correlation_radius_km,
        "strikes": [
            {
                "ts": as_utc(row.ts).isoformat(),
                "lat": row.lat,
                "lon": row.lon,
                "distance_km": round(row.distance_km, 3),
                "strength_ka": row.strength_ka,
                "east_km": round((row.lon - site_lon) * km_per_deg_lon, 3),
                "north_km": round((row.lat - site_lat) * KM_PER_DEG_LAT, 3),
            }
            for row in rows
        ],
        "count": len(rows),
        "simulated": True,
    }


@router.get("/surges")
def surge_history(
    session: SessionDep,
    asset_id: AssetFilterDep = None,
    limit: LimitDep = SURGE_HISTORY_DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Recent surge events, newest first, with counts per class (FR-SG-07, FR-SG-08).

    ``asset_id`` is an exact match, not a prefix: asset ids are unique and the UI
    passes them straight from the triage response. Both counts and rows describe
    the same filtered set, so a panel can never show "3 unknown" above a table
    that only lists one of them.
    """
    limit = max(1, min(limit, SURGE_HISTORY_MAX_LIMIT))

    rows_statement = (
        select(SurgeEventModel)
        # id breaks ties: the simulator can emit two surges with the same ts, and
        # an unstable order would make the list jump between two identical polls.
        .order_by(SurgeEventModel.ts.desc(), SurgeEventModel.id.desc())
        .limit(limit)
    )
    counts_statement = select(
        SurgeEventModel.surge_class,
        func.count(),
    ).group_by(SurgeEventModel.surge_class)

    # The filter is applied to both statements, but only when one is needed: an
    # unconditional ``.where(*[])`` reads as a no-op while implying a filter.
    if asset_id is not None:
        rows_statement = rows_statement.where(SurgeEventModel.asset_id == asset_id)
        counts_statement = counts_statement.where(SurgeEventModel.asset_id == asset_id)

    rows = list(session.scalars(rows_statement))

    counts: dict[str, int] = dict.fromkeys(SURGE_CLASSES, 0)
    for surge_class, count in session.execute(counts_statement):
        # A class the enum does not know about (an older row, a future one) is
        # still counted rather than dropped, so the totals always add up.
        counts[surge_class] = int(count)

    events = [
        {
            # SQLite hands back naive datetimes for a timezone-aware column, so
            # the stamp is normalised before serialising (TR-DAT-06).
            "ts": as_utc(row.ts).isoformat(),
            "asset_id": row.asset_id,
            "surge_class": row.surge_class,
            "peak_v": row.peak_v,
            "rise_us": row.rise_us,
            "duration_us": row.duration_us,
            "dose_increment": row.dose_increment,
        }
        for row in rows
    ]
    return {"events": events, "counts": counts}


__all__ = [
    "SURGE_CLASSES",
    "SURGE_HISTORY_DEFAULT_LIMIT",
    "SURGE_HISTORY_MAX_LIMIT",
    "get_http_client",
    "recommendations",
    "router",
    "sim_base_url",
    "surge_history",
    "triage",
]
