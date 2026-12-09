"""Router tests for the storm API and the simulator proxy (FR-SG-09, FR-STM-01..02, TR-SEC-04..05).

Each router is mounted on a fresh ``FastAPI()`` so nothing depends on the order
Thiyane registers routers in ``backend/app/main.py``. The database is a temporary
SQLite file and the simulator is an ``httpx.MockTransport``, so no test touches
the network or the developer's real database (TR-QA-02).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.api import sim as sim_api
from backend.app.api import storm as storm_api
from backend.app.config import load_config
from backend.app.db import Base, get_session
from backend.app.models import Asset, DoseState, StrikeModel, SurgeEventModel

T0 = datetime(2026, 1, 5, 14, 0, 0, tzinfo=UTC)


@pytest.fixture()
def session_factory(tmp_path: Any) -> Iterator[sessionmaker[Session]]:
    """A throwaway SQLite file with every table created."""
    engine = create_engine(f"sqlite:///{tmp_path / 'storm-test.db'}", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture()
def seeded(session_factory: sessionmaker[Session]) -> None:
    """Two assets, a storm on day 2, and dose state above and below the warning line."""
    cfg = load_config()
    warn = cfg.surge.spd_warning_pct
    with session_factory() as session:
        session.add_all(
            [
                Asset(id="CH-1", name="Chiller 1", type="chiller"),
                Asset(id="PU-1", name="Pump 1", type="pump"),
                Asset(id="SPD-1", name="SPD 1", type="spd"),
                Asset(id="SPD-2", name="SPD 2", type="spd"),
            ]
        )
        # Storm A (days 2) and a later lone strike (day 6) => last storm is the lone one.
        start = T0 + timedelta(hours=24)
        session.add_all(
            [
                StrikeModel(ts=start, lat=3.1, lon=101.6, strength_ka=-30.0, distance_km=2.0),
                StrikeModel(
                    ts=start + timedelta(minutes=20),
                    lat=3.1,
                    lon=101.6,
                    strength_ka=-25.0,
                    distance_km=3.0,
                ),
                StrikeModel(
                    ts=start + timedelta(days=4),
                    lat=3.1,
                    lon=101.6,
                    strength_ka=-20.0,
                    distance_km=1.0,
                ),
            ]
        )
        session.add_all(
            [
                SurgeEventModel(
                    asset_id="CH-1",
                    ts=start + timedelta(minutes=5),
                    peak_v=2500.0,
                    rise_us=8.0,
                    duration_us=80.0,
                    energy_j=300.0,
                    start_cmd=False,
                    surge_class="LIGHTNING_SURGE",
                    dose_increment=12.0,
                ),
                SurgeEventModel(
                    asset_id="PU-1",
                    ts=start + timedelta(minutes=10),
                    peak_v=2000.0,
                    rise_us=9.0,
                    duration_us=70.0,
                    energy_j=250.0,
                    start_cmd=False,
                    surge_class="LIGHTNING_SURGE",
                    dose_increment=30.0,
                ),
                # A second lone-strike survivor, so the last window still has dose.
                SurgeEventModel(
                    asset_id="CH-1",
                    ts=start + timedelta(days=4, minutes=1),
                    peak_v=2100.0,
                    rise_us=7.0,
                    duration_us=90.0,
                    energy_j=280.0,
                    start_cmd=False,
                    surge_class="LIGHTNING_SURGE",
                    dose_increment=6.0,
                ),
                DoseState(asset_id="SPD-1", dose=1.0, spd_consumed_pct=warn + 15, updated_at=T0),
                DoseState(asset_id="SPD-2", dose=1.0, spd_consumed_pct=warn - 20, updated_at=T0),
            ]
        )
        session.commit()


def _app(factory: sessionmaker[Session], transport: httpx.MockTransport | None = None) -> FastAPI:
    """Fresh app with the router plus dependency overrides for DB and simulator."""
    app = FastAPI()

    def _session() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.include_router(storm_api.router)
    app.dependency_overrides[get_session] = _session
    if transport is not None:
        # A new client per request: the router closes what it was given, and
        # a closed MockTransport client would fail the second test in a run.
        app.dependency_overrides[storm_api.get_http_client] = lambda: httpx.Client(
            transport=transport
        )
    return app


def _sim_app(transport: httpx.MockTransport) -> FastAPI:
    """The proxy router on a bare app, with the simulator client mocked out."""
    app = FastAPI()
    app.include_router(sim_api.router)

    def _client() -> Iterator[httpx.Client]:
        client = httpx.Client(transport=transport)
        try:
            yield client
        finally:
            client.close()

    app.dependency_overrides[sim_api.sim_client] = _client
    return app


# -- storm triage -----------------------------------------------------------


def test_triage_ranks_the_last_storm_by_dose(session_factory: Any, seeded: None) -> None:
    """AT-05: ranked by summed dose inside the most recent storm window."""
    app = _app(session_factory)
    with TestClient(app) as client:
        body = client.get("/api/storm/triage").json()
    assert body["window"] is not None
    assert body["assets"] == [{"asset_id": "CH-1", "dose": 6.0}]


def test_triage_uses_only_rows_inside_the_window(session_factory: Any, seeded: None) -> None:
    """The day-2 surges (12.0 and 30.0) must not leak into the day-6 storm."""
    app = _app(session_factory)
    with TestClient(app) as client:
        ranked = client.get("/api/storm/triage").json()["assets"]
    doses = {row["asset_id"]: row["dose"] for row in ranked}
    assert doses == {"CH-1": 6.0}


def test_triage_without_strikes_returns_a_null_window(session_factory: Any) -> None:
    """No strikes: report nothing rather than inventing a window."""
    app = _app(session_factory)
    with TestClient(app) as client:
        body = client.get("/api/storm/triage").json()
    assert body["window"] is None
    assert body["assets"] == []


# -- recommendations --------------------------------------------------------


def _forecast_transport(minutes_until: float) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/forecast"
        return httpx.Response(
            200,
            json={
                "next_storm_start": (T0 + timedelta(minutes=minutes_until)).isoformat(),
                "next_storm_end": (T0 + timedelta(minutes=minutes_until + 120)).isoformat(),
                "minutes_until": minutes_until,
                "simulated": True,
            },
        )

    return httpx.MockTransport(handler)


def test_recommendations_name_the_spd_above_the_warning_line(
    session_factory: Any, seeded: None
) -> None:
    """FR-STM-02: only the SPD at or above spd_warning_pct is named."""
    cfg = load_config()
    lead = cfg.storm_mode.forecast_lead_minutes
    app = _app(session_factory, _forecast_transport(lead - 5))
    with TestClient(app) as client:
        body = client.get("/api/storm/recommendations").json()
    assert body["forecast_unavailable"] is False
    assert "Switch servers to UPS" in body["actions"]
    assert "Prepare generators" in body["actions"]
    assert any("SPD-1" in action for action in body["actions"])
    assert not any("SPD-2" in action for action in body["actions"])


def test_recommendations_empty_when_storm_is_far_away(
    session_factory: Any, seeded: None
) -> None:
    cfg = load_config()
    lead = cfg.storm_mode.forecast_lead_minutes
    app = _app(session_factory, _forecast_transport(lead + 60))
    with TestClient(app) as client:
        body = client.get("/api/storm/recommendations").json()
    assert body["actions"] == []


def test_recommendations_report_forecast_unavailable(session_factory: Any, seeded: None) -> None:
    """A dead simulator degrades to a labelled empty answer, not a 500."""

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("simulator down")

    app = _app(session_factory, httpx.MockTransport(handler))
    with TestClient(app) as client:
        response = client.get("/api/storm/recommendations")
    assert response.status_code == 200
    body = response.json()
    assert body["forecast_unavailable"] is True
    assert body["actions"] == []


# -- simulator proxy --------------------------------------------------------


def _ok_transport(status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, json={"detail": "simulator said no"})
        return httpx.Response(200, json={"path": request.url.path, "ok": True})

    return httpx.MockTransport(handler)


def test_sim_proxy_forwards_and_returns_the_body(monkeypatch: Any) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()
    app = _sim_app(_ok_transport())
    with TestClient(app) as client:
        body = client.get("/api/sim/state").json()
        forecast = client.get("/api/sim/forecast").json()
    assert body == {"path": "/state", "ok": True}
    assert forecast == {"path": "/forecast", "ok": True}


def test_sim_proxy_passes_the_simulator_status_through(monkeypatch: Any) -> None:
    """A 404 from the simulator stays a 404 for the control panel."""
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()
    app = _sim_app(_ok_transport(status=404))
    with TestClient(app) as client:
        response = client.post("/api/sim/scenario", json={"name": "nope"})
    assert response.status_code == 404
    assert response.json()["detail"] == "simulator said no"


def test_sim_proxy_returns_403_outside_demo_mode(monkeypatch: Any) -> None:
    """TR-SEC-05: simulator controls are demo-only."""
    monkeypatch.setenv("DEMO_MODE", "false")
    sim_api.reset_rate_limit()
    app = _sim_app(_ok_transport())
    with TestClient(app) as client:
        assert client.get("/api/sim/state").status_code == 403
        assert client.post("/api/sim/clock", json={"action": "pause"}).status_code == 403


def test_sim_proxy_rate_limits_at_thirty_per_minute(monkeypatch: Any) -> None:
    """TR-SEC-04: the 31st request in a minute is rejected with 429."""
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()
    app = _sim_app(_ok_transport())
    with TestClient(app) as client:
        for _ in range(sim_api.RATE_LIMIT_REQUESTS):
            assert client.get("/api/sim/state").status_code == 200
        limited = client.get("/api/sim/state")
    assert limited.status_code == 429
    assert limited.headers["Retry-After"]


def test_sim_proxy_returns_503_when_the_simulator_is_down(monkeypatch: Any) -> None:
    """An unreachable simulator is a real failure, not a silent success."""
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    app = _sim_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        assert client.get("/api/sim/state").status_code == 503


def test_rate_limit_reset_clears_the_window(monkeypatch: Any) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()
    app = _sim_app(_ok_transport())
    with TestClient(app) as client:
        for _ in range(sim_api.RATE_LIMIT_REQUESTS):
            client.get("/api/sim/state")
        assert client.get("/api/sim/state").status_code == 429
        sim_api.reset_rate_limit()
        assert client.get("/api/sim/state").status_code == 200


def test_seeded_tables_are_queryable(session_factory: Any, seeded: None) -> None:
    """Guard for the fixture itself: 3 strikes and 3 surge rows are present."""
    with session_factory() as session:
        assert len(list(session.scalars(select(StrikeModel)))) == 3
        assert len(list(session.scalars(select(SurgeEventModel)))) == 3


# -- surge history (FR-SG-07, FR-SG-08) -------------------------------------


def _add_mixed_surges(factory: sessionmaker[Session]) -> None:
    """Add one MOTOR_STARTUP and one UNKNOWN beside the seeded lightning surges.

    Timestamps sit between the existing rows, so an ordering assertion has to
    look at the actual clock rather than at insertion order.
    """
    storm_start = T0 + timedelta(hours=24)
    with factory() as session:
        session.add_all(
            [
                SurgeEventModel(
                    asset_id="PU-1",
                    ts=storm_start + timedelta(minutes=7),
                    peak_v=900.0,
                    rise_us=40.0,
                    duration_us=300.0,
                    energy_j=40.0,
                    start_cmd=True,
                    surge_class="MOTOR_STARTUP",
                    dose_increment=0.0,
                ),
                SurgeEventModel(
                    asset_id="CH-1",
                    ts=storm_start + timedelta(minutes=8),
                    peak_v=1500.0,
                    rise_us=20.0,
                    duration_us=150.0,
                    energy_j=90.0,
                    start_cmd=False,
                    surge_class="UNKNOWN",
                    dose_increment=4.0,
                ),
            ]
        )
        session.commit()


def test_surge_history_is_newest_first(session_factory: Any, seeded: None) -> None:
    """FR-SG-07: the list opens with the most recent surge."""
    app = _app(session_factory)
    with TestClient(app) as client:
        body = client.get("/api/storm/surges").json()

    stamps = [datetime.fromisoformat(event["ts"]) for event in body["events"]]
    assert len(stamps) == 3
    assert stamps == sorted(stamps, reverse=True)
    # The day-6 lone strike is the latest row in the fixture.
    assert body["events"][0]["asset_id"] == "CH-1"
    assert body["events"][0]["dose_increment"] == 6.0


def test_surge_history_timestamps_are_aware_utc(session_factory: Any, seeded: None) -> None:
    """TR-DAT-06: every stamp carries an offset, even out of SQLite."""
    app = _app(session_factory)
    with TestClient(app) as client:
        events = client.get("/api/storm/surges").json()["events"]

    for event in events:
        parsed = datetime.fromisoformat(event["ts"])
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timedelta(0)


def test_surge_history_filters_by_asset(session_factory: Any, seeded: None) -> None:
    """The asset filter is an exact match, and narrows the counts too."""
    app = _app(session_factory)
    with TestClient(app) as client:
        body = client.get("/api/storm/surges", params={"asset_id": "PU-1"}).json()

    assert [event["asset_id"] for event in body["events"]] == ["PU-1"]
    assert body["counts"]["LIGHTNING_SURGE"] == 1
    assert body["counts"]["MOTOR_STARTUP"] == 0
    assert body["counts"]["UNKNOWN"] == 0


def test_surge_history_unknown_asset_returns_nothing(session_factory: Any, seeded: None) -> None:
    """An unknown id is an empty list, not a 404: the panel renders it as such."""
    app = _app(session_factory)
    with TestClient(app) as client:
        response = client.get("/api/storm/surges", params={"asset_id": "NOPE-9"})

    assert response.status_code == 200
    assert response.json()["events"] == []
    assert set(response.json()["counts"].values()) == {0}


def test_surge_history_counts_every_class(session_factory: Any, seeded: None) -> None:
    """All three classes are reported, including the ones with zero rows."""
    _add_mixed_surges(session_factory)
    app = _app(session_factory)
    with TestClient(app) as client:
        counts = client.get("/api/storm/surges").json()["counts"]

    assert counts == {"LIGHTNING_SURGE": 3, "MOTOR_STARTUP": 1, "UNKNOWN": 1}


def test_surge_history_limit_truncates_without_changing_counts(
    session_factory: Any, seeded: None
) -> None:
    """`limit` caps the rows; the counts still describe the whole filtered set."""
    _add_mixed_surges(session_factory)
    app = _app(session_factory)
    with TestClient(app) as client:
        body = client.get("/api/storm/surges", params={"limit": 2}).json()

    assert len(body["events"]) == 2
    assert sum(body["counts"].values()) == 5


def test_surge_history_limit_above_the_cap_is_rejected(
    session_factory: Any, seeded: None
) -> None:
    """A limit over 500 is a client error, not a silent clamp to 500."""
    app = _app(session_factory)
    with TestClient(app) as client:
        too_big = client.get("/api/storm/surges", params={"limit": 501})
        at_cap = client.get("/api/storm/surges", params={"limit": 500})

    assert too_big.status_code == 422
    assert at_cap.status_code == 200
    assert len(at_cap.json()["events"]) == 3


def test_surge_history_defaults_to_fifty_rows(session_factory: Any, seeded: None) -> None:
    """The documented default is served when the caller passes no limit."""
    app = _app(session_factory)
    with TestClient(app) as client:
        response = client.get("/api/storm/surges")

    assert response.status_code == 200
    assert len(response.json()["events"]) == 3
    assert storm_api.SURGE_HISTORY_DEFAULT_LIMIT == 50
