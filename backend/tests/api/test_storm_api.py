"""Storm REST API tests (FR-SG-09, FR-STM-01, FR-STM-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from backend.app.models import Asset, DoseState, StrikeModel, SurgeEventModel

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def _seed(session) -> None:
    session.add(
        Asset(
            id="CH-1", name="Chiller", type="chiller", criticality=0.9, rated_kw=350, spd_id="SPD-1"
        )
    )
    session.add(DoseState(asset_id="SPD-1", dose=0.0, spd_consumed_pct=90.0))
    session.add(
        StrikeModel(ts=NOW - timedelta(minutes=10), lat=1.0, lon=1.0, strength_ka=20, distance_km=1)
    )
    session.add(
        SurgeEventModel(
            asset_id="CH-1",
            ts=NOW - timedelta(minutes=10),
            peak_v=3000,
            rise_us=5,
            duration_us=50,
            energy_j=100,
            surge_class="LIGHTNING_SURGE",
            dose_increment=3.0,
        )
    )
    session.commit()


def test_storm_triage_endpoint(client: TestClient, session) -> None:
    _seed(session)
    response = client.get("/api/storm/triage")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data[0]["asset_id"] == "CH-1"
    assert data[0]["dose_absorbed"] == 3.0
    assert data[0]["rank"] == 1


def test_storm_recommendations_endpoint(client: TestClient, session) -> None:
    _seed(session)
    response = client.get("/api/storm/recommendations?minutes_to_storm=10")
    assert response.status_code == 200, response.text
    data = response.json()
    assert isinstance(data, list)
    assert any("SPD-1" in item for item in data)
    assert any("UPS" in item for item in data)
