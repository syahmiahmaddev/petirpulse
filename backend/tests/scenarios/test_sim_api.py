"""Acceptance-scenario tests through the simulator API (AT-01, AT-06, AT-10).

Each test starts a scenario on the real FastAPI app and reads the same endpoints
the demo control panel and the edge service use. The real-time scheduler is
replaced by a no-op and the clock is driven explicitly, so results never depend
on wall time (TR-QA-02 asks for fixed, reproducible scenario tests).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.sim import main as sim_main

START = datetime(2026, 1, 5, tzinfo=UTC)


async def _no_scheduler(_runtime: Any) -> None:
    """Replacement for the real-time scheduler inside tests."""
    while True:
        await asyncio.sleep(3600)


@pytest.fixture()
def app_runtime(sim_config, app_config, ground_truth, tmp_path, monkeypatch) -> Iterator[Any]:
    def factory() -> sim_main.SimRuntime:
        engine = sim_main.SimEngine(
            sim_config,
            app_config=app_config,
            start_ts=START,
            ground_truth_recorder=ground_truth,
        )
        return sim_main.SimRuntime(engine=engine, config=sim_config, clock=engine.clock)

    # pytest's own tmp_path: run the suite with --basetemp=<repo>/.local/pytest-tmp
    # when the default /tmp base is not writable, never write into the repo.
    monkeypatch.setattr(sim_main, "_scheduler", _no_scheduler)
    monkeypatch.setattr(sim_main, "build_runtime", factory)
    monkeypatch.setenv("PETIRPULSE_GROUND_TRUTH_DB", str(tmp_path / "gt.db"))
    monkeypatch.setattr(sim_main, "RUNTIME", None)
    yield factory()


@pytest.fixture()
def client(app_runtime: Any) -> Any:
    sim_main.RUNTIME = app_runtime
    with TestClient(sim_main.app) as test_client:
        test_client.runtime = sim_main.get_runtime()  # type: ignore[attr-defined]
        yield test_client
    sim_main.RUNTIME = None


def _advance(runtime: Any, hours: float) -> list[dict[str, Any]]:
    runtime.clock.pause()
    produced = runtime.engine.advance_to(runtime.engine.generator.start_ts + timedelta(hours=hours))
    return [message for _, messages in produced for message in messages]


def _chamber(messages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {m["payload"]["asset_id"]: m["payload"] for m in messages if m["kind"] == "RawReading"}


def test_health_and_state_defaults(client: Any) -> None:
    assert client.get("/health").json()["status"] == "ok"
    state = client.get("/state").json()
    assert state["scenario"]["active"] is False
    assert state["raw_bytes"] == 0
    assert set(state["links"]) == {"node-ch1", "node-pu1", "node-pu2", "node-sb1"}
    assert state["config"]["power_factor"] == 0.9


def test_hot_afternoon_raises_power_in_proportion_to_temperature(client: Any) -> None:
    """AT-01, FR-CS-04 input: warmer air explains the extra chiller load."""
    runtime = client.runtime  # type: ignore[attr-defined]
    runtime.clock.pause()

    assert client.post("/scenario", json={"name": "hot_afternoon"}).status_code == 200
    hot = _chamber(runtime.engine.generate_tick(70))  # 22:00 on day 3, inside the 72 h wave

    # Same seed, no wave: the only difference must be the weather and its load.
    twin = _twin(runtime, 70)
    delta_t = hot["CH-1"]["outdoor_temp_c"] - twin["CH-1"]["outdoor_temp_c"]
    assert delta_t >= 6.0
    ratio = hot["CH-1"]["power_kw"] / twin["CH-1"]["power_kw"]
    per_degree = (ratio - 1.0) / delta_t
    assert 0.005 < per_degree < 0.08, "chiller load must follow temperature, bounded"
    assert hot["PU-1"]["power_kw"] == pytest.approx(twin["PU-1"]["power_kw"])


def _twin(runtime: Any, index: int) -> dict[str, dict[str, Any]]:
    """Fault-free, wave-free twin engine with the same seed, for a fair comparison."""
    from backend.sim.streamer import SimEngine

    twin = SimEngine(
        runtime.engine.config,
        app_config=runtime.engine.generator.app_config,
        start_ts=runtime.engine.generator.start_ts,
    )
    return _chamber(twin.generate_tick(index))


def test_clock_actions_and_validation(client: Any) -> None:
    assert client.post("/clock", json={"action": "pause"}).json()["playing"] is False
    assert (
        client.post("/clock", json={"action": "speed", "speed": 12}).json()[
            "speed_hours_per_second"
        ]
        == 12
    )
    before = client.get("/state").json()["clock"]["day"]
    client.post("/clock", json={"action": "fast_forward", "days": 14})
    assert client.get("/state").json()["clock"]["day"] >= before + 14
    assert client.post("/clock", json={"action": "speed", "speed": 0}).status_code == 422
    assert client.post("/clock", json={"action": "play"}).json()["playing"] is True


def test_unknown_scenario_and_node_return_errors(client: Any) -> None:
    assert client.post("/scenario", json={"name": "does_not_exist"}).status_code == 404
    assert client.post("/link", json={"node_id": "node-x", "state": "DOWN"}).status_code == 404
    assert (
        client.post("/link", json={"node_id": "node-ch1", "state": "SIDEWAYS"}).status_code == 422
    )
    assert client.post("/scenario", json={"name": ""}).status_code == 422


def test_drift_after_storm_then_fourteen_days(client: Any) -> None:
    """AT-06: storm, fast-forward 14 days, the chiller residual is clearly visible."""
    runtime = client.runtime  # type: ignore[attr-defined]
    assert client.post("/scenario", json={"name": "drift_after_storm"}).status_code == 200
    early = _chamber(runtime.engine.generate_tick(20))["CH-1"][
        "power_kw"
    ]  # office hours, pre-fault
    client.post("/clock", json={"action": "fast_forward", "days": 14})
    runtime.engine.advance_to(runtime.clock.now)
    state = client.get("/state").json()
    assert state["clock"]["day"] >= 14
    assert state["scenario"]["active"] is True

    # 14 days is past the 3-day test run, so inspect a sample inside the run
    # (the service simply stops producing ticks beyond the configured window) and
    # compare against the fault-free twin at the same clock hour.
    late = _chamber(runtime.engine.generate_tick(70))["CH-1"][
        "power_kw"
    ]  # office hours, fault ramped
    twin = _twin(runtime, 70)["CH-1"]["power_kw"]
    assert late > twin, "fouled chiller must draw more than the clean twin"
    assert late > early * 1.005


def test_link_endpoint_silences_the_node(client: Any) -> None:
    """AT-04 input through the control API: every node hosts at least one asset."""
    runtime = client.runtime  # type: ignore[attr-defined]
    node, asset = "node-sb1", "SB-1"
    assert asset in runtime.engine.generator.node_assets[node]
    assert client.post("/link", json={"node_id": node, "state": "DOWN"}).status_code == 200
    messages = runtime.engine.generate_tick(5)
    assert asset not in _chamber(messages)
    heartbeats = {
        m["payload"]["node_id"]: m["payload"] for m in messages if m["kind"] == "NodeHeartbeat"
    }
    assert heartbeats[node]["state"] == "DOWN"
    assert heartbeats[node]["loss_pct"] == pytest.approx(100.0)
    assert heartbeats[node]["simulated"] is True
    assert client.get("/state").json()["links"][node]["state"] == "DOWN"
    assert client.post("/link", json={"node_id": node, "state": "UP"}).status_code == 200
    assert asset in _chamber(runtime.engine.generate_tick(5))


def test_pu2_streams_on_its_own_node(client: Any) -> None:
    """Review fix: each asset maps to node-<asset id> when that node exists."""
    runtime = client.runtime  # type: ignore[attr-defined]
    nodes = runtime.engine.generator.node_assets
    assert nodes["node-pu2"] == ["PU-2"]
    assert nodes["node-pu1"] == ["PU-1"]

    heartbeat_nodes = {
        m["payload"]["node_id"]: m
        for m in runtime.engine.generate_tick(5)
        if m["kind"] == "NodeHeartbeat"
    }
    assert heartbeat_nodes["node-pu2"]["payload"]["state"] == "UP"

    assert client.post("/link", json={"node_id": "node-pu2", "state": "DOWN"}).status_code == 200
    silenced = runtime.engine.generate_tick(5)
    chambers = _chamber(silenced)
    assert "PU-2" not in chambers
    assert {"PU-1", "CH-1", "SB-1"} <= set(chambers), "only PU-2 may go silent"
    down = {m["payload"]["node_id"]: m["payload"] for m in silenced if m["kind"] == "NodeHeartbeat"}
    assert down["node-pu2"]["state"] == "DOWN"
    assert down["node-pu1"]["state"] == "UP"

    assert client.post("/link", json={"node_id": "node-pu2", "state": "UP"}).status_code == 200
    assert _chamber(runtime.engine.generate_tick(5))["PU-2"]["node_id"] == "node-pu2"


def test_every_stream_message_is_enveloped(client: Any) -> None:
    """Every frame is {"v": 1, "type": ..., "data": {...}} with a known type."""
    client.post("/clock", json={"action": "pause"})
    runtime = client.runtime  # type: ignore[attr-defined]
    runtime.engine.advance_to(runtime.engine.generator.start_ts + timedelta(hours=3))
    known = {"RawReading", "RawSurgeEvent", "Strike", "NodeHeartbeat"}
    received: list[dict[str, Any]] = []
    with client.websocket_connect("/stream") as websocket:
        for _ in range(8):
            received.append(json.loads(websocket.receive_text()))
    assert received
    for frame in received:
        assert set(frame) == {"v", "type", "data"}, frame
        assert frame["v"] == 1
        assert frame["type"] in known
        assert isinstance(frame["data"], dict) and frame["data"]["schema_version"] == "1"


def test_repair_endpoint_removes_the_fault(client: Any) -> None:
    """AT-10, FR-SIM-10: after POST /repair the chiller is fault free again."""
    runtime = client.runtime  # type: ignore[attr-defined]
    client.post("/scenario", json={"name": "mark_fixed"})
    runtime.clock.pause()
    base = runtime.engine.generator.start_ts
    runtime.clock.current = base + timedelta(hours=20)  # fault fully ramped
    faulted = _chamber(runtime.engine.generate_tick(20))["CH-1"]["power_kw"]
    clean_before = runtime.engine.generator.readings["CH-1"].power_kw[20]
    assert faulted > clean_before  # the fouling is visible before the repair

    response = client.post("/repair", json={"asset_id": "CH-1"}).json()
    assert response["faults_removed"]

    runtime.clock.current = base + timedelta(hours=21)
    repaired = _chamber(runtime.engine.generate_tick(21))["CH-1"]["power_kw"]
    clean = runtime.engine.generator.readings["CH-1"].power_kw[21]
    assert repaired == pytest.approx(clean, abs=1e-3)


def test_state_counts_raw_bytes(client: Any) -> None:
    """FR-NET-01: the raw-byte counter grows with the streamed raw samples."""
    _advance(client.runtime, 6)  # type: ignore[attr-defined]
    state = client.get("/state").json()
    assert state["raw_bytes"] > 0
    assert state["raw_samples"] >= 4 * 4
    assert client.get("/raw-bytes").json()["lane"] == "MACHINE"


def test_websocket_streams_valid_v1_json(client: Any) -> None:
    """TR-ARC-03: /stream emits enveloped v1 JSON the edge can validate."""
    client.post("/clock", json={"action": "pause"})
    runtime = client.runtime  # type: ignore[attr-defined]
    runtime.engine.advance_to(runtime.engine.generator.start_ts + timedelta(hours=3))
    received: list[dict[str, Any]] = []
    with client.websocket_connect("/stream") as websocket:
        for _ in range(6):  # one tick = 4 readings + 4 heartbeats
            received.append(json.loads(websocket.receive_text()))
    assert received
    payloads = [frame["data"] for frame in received]
    assert all(payload["schema_version"] == "1" for payload in payloads)
    kinds = {frame["type"] for frame in received}
    assert "RawReading" in kinds
    assert "scenario" not in json.dumps(received)
