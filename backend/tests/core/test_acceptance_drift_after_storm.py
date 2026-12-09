"""Phase 3 acceptance: the ``drift_after_storm`` scenario end to end, in one process.

AT-06 input: a storm, then the chiller drifts for fourteen days. The real
``EdgeEngine`` turns the simulator's stream into edge messages, the real core
API (the FastAPI application over HTTP) stores them and ranks the issue, and the
work-order loop runs: an operator creates the order and marks it ``FIXED``,
which repairs the simulator's injected fault, and the order closes itself once
the residual has been back in band for a day (FR-WO-01..04, FR-RK-01..07).

The simulator's real-time scheduler is replaced by a no-op and the clock is set
explicitly per tick, so the run is reproducible (TR-QA-02). The ground-truth
recorder is a no-op: nothing on the edge or core path may read it (TR-ARC-05).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from shared.schemas.messages_v1 import frame

from backend.app.config import AppConfig, load_config
from backend.edge.engine import EdgeEngine
from backend.sim import main as sim_main
from backend.tests.core.conftest import FakeSimulator, build_core_app

START = datetime(2026, 1, 5, tzinfo=UTC)
TRAINING_DAYS = 15  # one day more than ``training_days``, so the baseline is fitted
MAX_TICKS = 30 * 24


async def _no_scheduler(_runtime: Any) -> None:
    while True:
        await asyncio.sleep(3600)


class ForwardingSimulator(FakeSimulator):
    """The core's view of the simulator: a real ``POST /repair`` on the sim app."""

    def __init__(self, sim_client: TestClient) -> None:
        super().__init__()
        self.sim = sim_client

    def handler(self, request: httpx.Request) -> httpx.Response:
        forwarded = self.sim.post(request.url.path, json=json.loads(request.content))
        self.repairs.append(json.loads(request.content))
        return httpx.Response(forwarded.status_code, json=forwarded.json())


@pytest.fixture()
def cfg() -> AppConfig:
    return load_config()


@pytest.fixture()
def sim_runtime(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    def factory() -> sim_main.SimRuntime:
        engine = sim_main.SimEngine(
            sim_main.SimConfig.from_app_config(cfg),
            app_config=cfg,
            start_ts=START,
            ground_truth_recorder=lambda **_: None,
        )
        return sim_main.SimRuntime(engine=engine, config=engine.config, clock=engine.clock)

    monkeypatch.setattr(sim_main, "_scheduler", _no_scheduler)
    monkeypatch.setattr(sim_main, "build_runtime", factory)
    monkeypatch.setattr(sim_main, "RUNTIME", None)
    runtime = factory()
    sim_main.RUNTIME = runtime
    runtime.clock.pause()
    yield runtime
    sim_main.RUNTIME = None


class Pipeline:
    """Simulator tick -> edge engine -> core API, the path the demo takes."""

    def __init__(self, runtime: Any, core: TestClient) -> None:
        self.runtime = runtime
        self.core = core
        self.edge = EdgeEngine(load_config())
        self.candidates: list[dict[str, Any]] = []
        self.index = -1

    def run_tick(self) -> None:
        self.index += 1
        # The simulator's clock must agree with the tick it is producing: the
        # repair endpoint stops faults at ``clock.now``.
        self.runtime.clock.current = self.runtime.engine.generator.timestamps[self.index]
        # Exactly what the simulator's stream socket sends: the v1 frame.
        for tick_message in self.runtime.engine.generate_tick(self.index):
            stream_frame = frame(tick_message["kind"], tick_message["payload"])
            for message_type, payload in self.edge.handle(stream_frame):
                response = self.core.post(f"/internal/edge/{message_type}", json=payload)
                assert response.status_code == 202, (message_type, response.text)
                if message_type == "anomaly_candidate":
                    self.candidates.append(payload)

    def run_until(self, predicate: Any, start: int, stop: int = MAX_TICKS) -> int:
        """Advance ticks from ``start`` until ``predicate()`` holds; returns the tick."""
        for tick in range(start, stop):
            self.index = tick - 1
            self.run_tick()
            if predicate():
                return tick
        return -1


def issues(core: TestClient) -> list[dict[str, Any]]:
    return core.get("/api/issues").json()["issues"]


def test_drift_after_storm_runs_end_to_end(
    sim_runtime: Any, session_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config()
    with TestClient(sim_main.app) as sim_client:
        core_app = build_core_app(session_factory, ForwardingSimulator(sim_client), monkeypatch)
        with TestClient(core_app) as core:
            pipeline = Pipeline(sim_runtime, core)

            # 1. A healthy fortnight: the baseline is fitted and nothing is raised.
            healthy_until = TRAINING_DAYS * 24
            assert pipeline.run_until(lambda: issues(core), 0, healthy_until) == -1
            assert issues(core) == []

            # 2. The storm hits; dose accumulates and the fault ramps up.
            started = sim_client.post("/scenario", json={"name": "drift_after_storm"})
            assert started.status_code == 200, started.text
            storm_tick = pipeline.run_until(
                lambda: core.get("/api/assets/CH-1/timeline").json()["dose"]["dose"] > 0,
                healthy_until,
            )
            assert storm_tick > 0, "the scenario's surge must add dose to CH-1"
            surges = core.get("/api/assets/CH-1/timeline").json()["surges"]
            assert any(surge["surge_class"] == "LIGHTNING_SURGE" for surge in surges)
            spd = next(a for a in core.get("/api/assets").json()["assets"] if a["id"] == "SPD-1")
            assert spd["spd_consumed_pct"] is not None and spd["spd_consumed_pct"] > 0

            # 3. The drift appears as a ranked issue. No work order exists yet.
            def chiller_drift() -> bool:
                return any(i["asset_id"] == "CH-1" and i["kind"] == "DRIFT" for i in issues(core))

            drift_tick = pipeline.run_until(chiller_drift, storm_tick + 1)
            assert drift_tick > 0, "the fouled chiller must raise a DRIFT candidate"
            issue = next(
                i for i in issues(core) if i["asset_id"] == "CH-1" and i["kind"] == "DRIFT"
            )
            assert issue["status"] == "AWAITING_TRIAL"
            assert issue["verdict"] is None
            assert 0.0 < issue["score"] <= 1.0
            assert issue["time_left_days"]["low"] is not None
            assert all(a["open_work_orders"] == 0 for a in core.get("/api/assets").json()["assets"])

            # 4. Operator loop: create, start, fix. Fixing repairs the simulator.
            created = core.post(
                "/api/work-orders", json={"issue_id": issue["id"], "summary_en": "Clean condenser"}
            )
            assert created.status_code == 201, created.text
            order_id = created.json()["id"]
            assert (
                core.patch(
                    f"/api/work-orders/{order_id}", json={"state": "IN_PROGRESS"}
                ).status_code
                == 200
            )
            fixed = core.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"})
            assert fixed.status_code == 200, fixed.text
            assert fixed.json()["state"] == "FIXED"
            assert (
                sim_runtime.engine.repairs and sim_runtime.engine.repairs[-1]["asset_id"] == "CH-1"
            )

            # 5. Recovery is earned: the order closes once the residual is back in band.
            def closed() -> bool:
                return core.get(f"/api/work-orders/{order_id}").json()["state"] == "CLOSED"

            closed_tick = pipeline.run_until(closed, drift_tick + 1)
            assert closed_tick > 0, "the order must close itself after the recovery window"
            order = core.get(f"/api/work-orders/{order_id}").json()
            assert order["recovered_at"] is not None
            assert order["recovery"]["confirmed"] is True
            assert order["recovery"]["hours_in_band"] >= cfg.chillersense.recovery_hours
            assert core.get(f"/api/issues/{issue['id']}").json()["status"] == "RESOLVED"
