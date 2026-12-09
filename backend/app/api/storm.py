"""Storm mode and post-storm triage REST API (FR-SG-09, FR-STM-01, FR-STM-02).

Endpoints:
- GET /api/storm/triage          post-storm ranked inspection list
- GET /api/storm/recommendations  storm-mode precautions
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.config import load_config
from backend.app.db import get_session
from backend.app.storm import (
    StormTriage,
    storm_mode_recommendations,
)

router = APIRouter(tags=["storm"])


class StormTriageResponse(BaseModel):
    asset_id: str
    asset_type: str
    dose_absorbed: float
    spd_consumed_pct: float | None
    rank: int


@router.get("/api/storm/triage", response_model=list[StormTriageResponse])
def get_storm_triage(
    session: Annotated[Session, Depends(get_session)],
) -> list[StormTriageResponse]:
    cfg = load_config()
    items = StormTriage(session, cfg).triage()
    return [
        StormTriageResponse(
            asset_id=item.asset_id,
            asset_type=item.asset_type,
            dose_absorbed=item.dose_absorbed,
            spd_consumed_pct=item.spd_consumed_pct,
            rank=item.rank,
        )
        for item in items
    ]


@router.get("/api/storm/recommendations")
def get_storm_recommendations(
    session: Annotated[Session, Depends(get_session)],
    minutes_to_storm: int | None = Query(default=None, alias="minutes_to_storm"),
    forecast_minutes: int | None = Query(default=None, alias="forecast_minutes"),
    forecast: int | None = Query(default=None, alias="forecast"),
) -> list[str]:
    cfg = load_config()
    if minutes_to_storm is not None:
        minutes = minutes_to_storm
    elif forecast_minutes is not None:
        minutes = forecast_minutes
    elif forecast is not None:
        minutes = forecast
    else:
        minutes = 0
    return storm_mode_recommendations(session, cfg, minutes_to_storm=minutes)
