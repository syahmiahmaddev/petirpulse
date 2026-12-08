"""Storm API: post-storm triage and pre-storm recommendations (FR-SG-09, FR-STM-01..02).

Thin routers only: rows are loaded here, the maths lives in ``backend.app.storm``
(AI_CODING_RULES §6). The simulator is reached over HTTP with a short timeout, so
a dead simulator degrades to ``forecast_unavailable`` instead of hanging the core
API (TR-ARC-03: processes talk only through documented interfaces).
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.models import DoseState, StrikeModel, SurgeEventModel
from backend.app.storm import last_storm_window, storm_recommendations, storm_triage

router = APIRouter(prefix="/api/storm", tags=["storm"])

FORECAST_TIMEOUT_S = 2.0


def sim_base_url() -> str:
    """Simulator base URL from the environment, falling back to config (TR-ARC-06)."""
    return os.getenv("SIM_URL") or load_config().env.sim_url


def get_http_client() -> httpx.Client:
    """Client factory, overridable in tests with an ``httpx.MockTransport``."""
    return httpx.Client(timeout=FORECAST_TIMEOUT_S)


def _get_config() -> AppConfig:
    return load_config()


@router.get("/triage")
def triage(
    session: Session = Depends(get_session),
    cfg: AppConfig = Depends(_get_config),
) -> dict[str, Any]:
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

    in_window = select(SurgeEventModel).where(
        SurgeEventModel.ts >= window.start,
        SurgeEventModel.ts <= window.end,
    )
    surge_rows = list(session.scalars(in_window))
    ranked = storm_triage(surge_rows, window)
    return {
        "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
        "storm": {"start": window.start.isoformat(), "end": window.end.isoformat()},
        "assets": ranked,
    }


@router.get("/recommendations")
def recommendations(
    http_client: httpx.Client = Depends(get_http_client),
    session: Session = Depends(get_session),
    cfg: AppConfig = Depends(_get_config),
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
