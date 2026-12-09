"""Prompt 0 kickoff smoke tests: config loader, schemas, and /health endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from shared.schemas.messages_v1 import (
    AnomalyCandidate,
    ByteCounter,
    DoseUpdate,
    LinkStatus,
    NodeHeartbeat,
    RawReading,
    RawSurgeEvent,
    ReadingSummary,
    SensorStatus,
    Strike,
    SurgeEventRecord,
)

from backend.app.config import load_config
from backend.app.main import app as core_app
from backend.edge.main import app as edge_app
from backend.sim.main import app as sim_app


def test_config_loads_defaults() -> None:
    cfg = load_config()
    assert cfg.simulation.seed == 42
    assert "CH-1" in cfg.assets
    assert cfg.trial.min_confidence == 0.60
    # The emission factor is set from a cited source, never invented (TR-SUS-03).
    assert cfg.ledger.grid_emission_factor_kg_per_kwh is not None
    assert cfg.ledger.emission_factor_source
    assert cfg.ledger.emission_factor_year is not None


def test_health_endpoints() -> None:
    for app, expected in [(core_app, "core"), (edge_app, "edge"), (sim_app, "simulator")]:
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "service": expected}


def test_shared_v1_schemas() -> None:
    now = datetime.now(UTC)
    assert (
        RawReading(asset_id="CH-1", node_id="node-ch1", ts=now, source_ts=now).schema_version == "1"
    )
    assert (
        RawSurgeEvent(
            event_id="e1",
            asset_id="CH-1",
            ts=now,
            peak_v=2000,
            rise_us=10,
            duration_us=50,
            energy_j=5,
        ).schema_version
        == "1"
    )
    assert (
        Strike(
            strike_id="s1", ts=now, lat=3.14, lon=101.68, strength_ka=30, distance_km=1.2
        ).schema_version
        == "1"
    )
    assert (
        NodeHeartbeat(
            node_id="node-ch1", ts=now, signal_dbm=-70, latency_ms=12, loss_pct=0.0
        ).schema_version
        == "1"
    )
    assert ReadingSummary(asset_id="CH-1", ts=now, source_ts=now, power=200.0).schema_version == "1"
    assert (
        SurgeEventRecord(
            event_id="e1",
            asset_id="CH-1",
            ts=now,
            peak_v=2000,
            rise_us=10,
            duration_us=50,
            energy_j=5,
            **{"class": "LIGHTNING_SURGE"},
            dose_increment=4.0,
        ).schema_version
        == "1"
    )
    assert DoseUpdate(asset_id="CH-1", dose=4.0, spd_consumed_pct=4.0).schema_version == "1"
    assert (
        AnomalyCandidate(
            asset_id="CH-1", kind="DRIFT", window_start=now, window_end=now
        ).schema_version
        == "1"
    )
    assert (
        SensorStatus(sensor_id="s-ch1-p", node_id="node-ch1", trust="TRUSTED").schema_version == "1"
    )
    assert (
        LinkStatus(
            node_id="node-ch1", state="UP", signal_dbm=-70, latency_ms=10, loss_pct=0.0
        ).schema_version
        == "1"
    )
    assert (
        ByteCounter(ts=now, raw_bytes=1000, summary_bytes=50, lane="MACHINE").schema_version == "1"
    )
