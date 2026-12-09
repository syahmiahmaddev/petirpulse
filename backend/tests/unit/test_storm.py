"""Storm mode and post-storm triage tests (FR-SG-09, FR-STM-01, FR-STM-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import load_config
from backend.app.db import Base
from backend.app.models import Asset, DoseState, StrikeModel, SurgeEventModel
from backend.app.storm import StormTriage, post_storm_triage, storm_mode_recommendations

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        yield db


def _seed(session: Session) -> None:
    session.add(
        Asset(
            id="CH-1", name="Chiller", type="chiller", criticality=0.9, rated_kw=350, spd_id="SPD-1"
        )
    )
    session.add(
        Asset(id="PU-1", name="Pump", type="pump", criticality=0.5, rated_kw=30, spd_id="SPD-1")
    )
    session.add(DoseState(asset_id="SPD-1", dose=0.0, spd_consumed_pct=80.0))
    # First storm: two close strikes.
    session.add(
        StrikeModel(ts=NOW - timedelta(hours=3), lat=1.0, lon=1.0, strength_ka=10, distance_km=2)
    )
    session.add(
        StrikeModel(
            ts=NOW - timedelta(hours=2, minutes=50), lat=1.0, lon=1.0, strength_ka=12, distance_km=2
        )
    )
    # Second storm: separated by more than the quiet window.
    session.add(
        StrikeModel(ts=NOW - timedelta(minutes=30), lat=1.0, lon=1.0, strength_ka=20, distance_km=1)
    )
    session.add(
        SurgeEventModel(
            asset_id="CH-1",
            ts=NOW - timedelta(hours=3),
            peak_v=3000,
            rise_us=5,
            duration_us=50,
            energy_j=100,
            surge_class="LIGHTNING_SURGE",
            dose_increment=4.0,
        )
    )
    session.add(
        SurgeEventModel(
            asset_id="PU-1",
            ts=NOW - timedelta(minutes=30),
            peak_v=2500,
            rise_us=5,
            duration_us=50,
            energy_j=80,
            surge_class="LIGHTNING_SURGE",
            dose_increment=1.5,
        )
    )
    session.commit()


def test_post_storm_triage_uses_last_storm(session: Session) -> None:
    _seed(session)
    items = post_storm_triage(session, load_config())
    assert [item.asset_id for item in items] == ["PU-1"]
    assert items[0].dose_absorbed == 1.5
    assert items[0].rank == 1


def test_storm_triage_empty_without_strikes(session: Session) -> None:
    assert StormTriage(session, load_config()).triage() == []


def test_storm_mode_recommendations_name_high_spds(session: Session) -> None:
    _seed(session)
    recs = storm_mode_recommendations(session, load_config(), minutes_to_storm=10)
    assert "Switch servers to UPS" in recs
    assert "Prepare generators" in recs
    assert any("SPD-1" in rec and "80%" in rec for rec in recs)


def test_storm_mode_recommendations_respect_forecast_lead(session: Session) -> None:
    _seed(session)
    recs = storm_mode_recommendations(session, load_config(), minutes_to_storm=120)
    assert recs == []
