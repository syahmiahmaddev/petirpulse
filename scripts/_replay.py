"""Offline, deterministic scenario replay into a throwaway core database.

Used by ``evaluate_detection.py``. For one
scenario it:

1. points the core at a temporary SQLite file (never ``data/petirpulse.db``);
2. generates the simulator's ticks in order, without the wall clock: the edge
   trains on the first ``chillersense.training_days``, then the scenario starts
   and the rest of the window is generated;
3. feeds every tick through the real edge engine and posts every edge message
   to the real core app (``/internal/edge/{type}``) through a test client.

Because nothing depends on the wall clock, the same scenario always produces the
same issues and the same evidence packets. Ground truth is read from the
scenario spec for scoring only; the core never sees it (TR-ARC-05).
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class Replay:
    scenario: str
    client: Any
    session_factory: Any
    cfg: Any
    ground_truth: dict[str, str] = field(default_factory=dict)
    fault_start: dict[str, Any] = field(default_factory=dict)
    edge_messages: int = 0
    # Assets whose sensors SensorDoctor marked UNTRUSTED at any point.
    untrusted_assets: set[str] = field(default_factory=set)


def start_tick_for(cfg: Any) -> int:
    """The tick the demo starts a scenario on: the first one after training.

    The autopilot pauses the clock and fast-forwards to exactly this tick's
    time (``start_hour`` below) before starting the scenario, so live and
    replayed runs start their faults at the same instant.
    """
    per_day = 24 * 60 / cfg.simulation.interval_minutes
    return int(cfg.chillersense.training_days * per_day) + 1


def scenario_names() -> list[str]:
    folder = REPO_ROOT / "backend" / "sim" / "scenarios"
    return sorted(path.stem for path in folder.glob("*.yaml"))


@contextmanager
def replay(scenario: str, wear_days: float | None = None) -> Iterator[Replay]:
    """Run ``scenario`` offline and yield a client on the resulting core state.

    The scenario starts at the first tick after the training period, exactly as
    the demo console's autopilot starts it. With ``wear_days`` the replay stops
    that many days later (what the autopilot fast-forwards), so the evidence
    packets match the live demo's; without it the whole window is generated.
    """
    with tempfile.TemporaryDirectory(prefix="petirpulse-replay-") as tmp:
        db_path = Path(tmp) / "replay.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
        os.environ.setdefault("DEMO_MODE", "true")

        from fastapi.testclient import TestClient
        from sqlalchemy.orm import sessionmaker

        import backend.app.db as db_module
        import backend.app.main as main_module
        from backend.app.config import load_config
        from backend.app.db import Base, create_db_engine, get_session
        from backend.edge.engine import EdgeEngine
        from backend.sim.main import build_runtime

        load_config.cache_clear() if hasattr(load_config, "cache_clear") else None
        cfg = load_config()
        engine = create_db_engine(f"sqlite:///{db_path}")
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
        db_module.SessionLocal = factory
        main_module.init_db = lambda: None
        app = main_module.create_app()

        def _session() -> Iterator[Any]:
            session = factory()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_session] = _session

        with TestClient(app) as client:
            runtime = build_runtime(cfg)
            sim = runtime.engine
            edge = EdgeEngine(cfg)
            ticks = sim.generator.n
            per_day = ticks / cfg.simulation.days
            start_tick = start_tick_for(cfg)
            end_tick = (
                ticks
                if wear_days is None
                else min(ticks, start_tick + round(wear_days * per_day) + 1)
            )

            state = Replay(
                scenario=scenario, client=client, session_factory=factory, cfg=cfg
            )
            for index in range(end_tick + 1):
                if index == start_tick + 1:
                    # Live, the clock is fast-forwarded to the start tick (which
                    # is generated), then the scenario starts at that instant.
                    sim.clock.reset(start_ts=sim.generator.ts_at(start_tick))
                    spec = sim.start_scenario(scenario)
                    for truth in spec.ground_truth:
                        state.ground_truth[truth.asset_id] = truth.true_cause
                    for window in sim.faults:
                        current = state.fault_start.get(window.asset_id)
                        if current is None or window.start < current:
                            state.fault_start[window.asset_id] = window.start
                for frame in sim.generate_tick(index):
                    message = {"v": 1, "type": frame["kind"], "data": frame["payload"]}
                    for kind, payload in edge.handle(message):
                        client.post(f"/internal/edge/{kind}", json=payload)
                        state.edge_messages += 1
                        if (
                            kind == "sensor_status"
                            and payload.get("trust") == "UNTRUSTED"
                        ):
                            state.untrusted_assets.add(
                                str(payload.get("sensor_id", "")).split(":")[0]
                            )
            yield state
        engine.dispose()
