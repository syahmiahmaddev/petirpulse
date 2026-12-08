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

import os
from datetime import timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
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

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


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


__all__ = ["get_http_client", "recommendations", "router", "sim_base_url", "triage"]
