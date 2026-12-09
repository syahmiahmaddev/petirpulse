"""PetirPulse Simulator Service entrypoint (port 8002, TR-ARC-01, TR-OBS-04).

Keeps the original ``GET /health`` and adds the Phase 1 surface:

``GET  /state``          clock, speed, scenario active, link states, raw-byte counter
``GET  /scenarios``      scenario names for the demo control panel (FR-SIM-08)
``WS   /stream``         RawReading, RawSurgeEvent, Strike, NodeHeartbeat at clock speed
``POST /scenario``       start a named scenario (AT-01..AT-11)
``POST /clock``          play, pause, speed, fast_forward (+14 days), reset
``POST /link``           drop, degrade or restore a node link
``POST /repair``         FR-SIM-10, called when a work order is marked fixed
``GET  /raw-bytes``      raw-versus-summary byte counter snapshot

Only this module (and ``backend/sim/ground_truth.py``) may touch ground truth
(TR-ARC-05). Scenario names are accepted on the control endpoints and returned in
``GET /state`` for the operator panel, but never appear on ``/stream``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from backend.app.config import load_config
from backend.sim.clock import SimClock
from backend.sim.generator import SimConfig
from backend.sim.ground_truth import init_ground_truth_db, record_ground_truth
from backend.sim.scenarios import list_scenarios
from backend.sim.streamer import SimEngine

logger = logging.getLogger("petirpulse.sim")

SCHEDULER_RESOLUTION_S = 0.02  # wall-clock no faster than this when catch-up is pending


# ---------------------------------------------------------------------------
# Request models (TR-INT-01: validate every request body)
# ---------------------------------------------------------------------------


class ScenarioRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    restart_clock: bool = False


class ClockRequest(BaseModel):
    action: Literal["play", "pause", "speed", "fast_forward", "reset"]
    speed: float | None = Field(default=None, gt=0, le=720)
    days: float | None = Field(default=None, ge=0, le=365)


class LinkRequest(BaseModel):
    node_id: str
    state: Literal["UP", "DEGRADED", "DOWN"]


class RepairRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=64)


# ---------------------------------------------------------------------------
# Runtime holder
# ---------------------------------------------------------------------------


def _make_recorder() -> Any:
    """Return the ground-truth writer.

    ``PETIRPULSE_GROUND_TRUTH_DB`` redirects the store, which the tests use so a
    test run never appends to the demo database. Writing still goes exclusively
    through ``record_ground_truth()`` (FR-SIM-09).
    """
    override = os.getenv("PETIRPULSE_GROUND_TRUTH_DB")
    path = Path(override) if override else None

    def _record(**kwargs: Any) -> Any:
        return record_ground_truth(db_path=path, **kwargs)

    return _record


@dataclass
class SimRuntime:
    """Everything the endpoints share. One process, one simulator."""

    engine: SimEngine
    config: SimConfig
    clock: SimClock
    scheduler_started: bool = False
    wall_elapsed_s: float = 0.0


def build_runtime(app_config: Any | None = None) -> SimRuntime:
    cfg = app_config if app_config is not None else load_config()
    sim_config = SimConfig.from_app_config(cfg)
    engine = SimEngine(
        sim_config,
        app_config=cfg,
        ground_truth_recorder=_make_recorder(),
    )
    return SimRuntime(engine=engine, config=sim_config, clock=engine.clock)


RUNTIME: SimRuntime | None = None


def get_runtime() -> SimRuntime:
    global RUNTIME
    if RUNTIME is None:
        RUNTIME = build_runtime()
    return RUNTIME


# ---------------------------------------------------------------------------
# Scheduler: moves the clock and pre-generates ticks (single writer)
# ---------------------------------------------------------------------------


async def _scheduler(runtime: SimRuntime) -> None:
    """Advance the clock in real time and keep the backlog warm.

    One task owns the clock so ticks are generated strictly in order. Ticks are
    pre-generated a few samples ahead of the clock so a websocket client always
    has something to read; the byte counter therefore stays deterministic for a
    given control-call sequence.
    """
    engine = runtime.engine
    step = SCHEDULER_RESOLUTION_S
    elapsed = 0.0
    while True:
        await asyncio.sleep(step)
        elapsed += step
        runtime.wall_elapsed_s = elapsed
        if not runtime.clock.playing:
            continue
        runtime.clock.advance(step)
        now = runtime.clock.now
        # Look ahead by one sample interval so the next tick is ready on time.
        engine.advance_to(now + timedelta(seconds=runtime.config.interval_minutes * 60 * 1.01))


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    override = os.getenv("PETIRPULSE_GROUND_TRUTH_DB")
    init_ground_truth_db(db_path=Path(override) if override else None)
    runtime = get_runtime()
    app.state.runtime = runtime
    # Resolve through the module so a test can rebind it to a no-op loop
    # (TR-QA-02: scenario tests must not depend on wall time).
    task = asyncio.create_task(_scheduler(runtime))
    runtime.scheduler_started = True
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="PetirPulse Simulator Service", version="0.2.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "simulator"}


@app.get("/state")
def state() -> dict[str, Any]:
    return get_runtime().engine.state()


@app.get("/scenarios")
def scenarios() -> dict[str, list[str]]:
    return {"scenarios": list_scenarios()}


@app.get("/forecast")
def forecast() -> dict[str, Any]:
    """Next storm relative to the simulated clock (FR-STM-01, TR-ARC-04).

    Reads the generator's storm schedule, not a real weather service: the
    payload is labelled ``simulated`` so no caller can mistake it for a forecast
    feed. Returns ``next_storm_start: None`` when the schedule is exhausted.
    """
    runtime = get_runtime()
    engine = runtime.engine
    now = engine.clock.now
    # ``generator.storms`` already holds (start, end) datetimes (see
    # ``_build_context``); the schedule is generated once, so nothing hidden.
    # A scenario's own storm (its lightning strikes) is forecast too, so the
    # storm demo gets its precaution warning before the first strike.
    windows = [*engine.generator.storms, *engine.scenario_storms()]
    upcoming = [(start, end) for start, end in windows if end >= now]
    if not upcoming:
        return {
            "next_storm_start": None,
            "next_storm_end": None,
            "minutes_until": None,
            "simulated": True,
        }
    start, end = min(upcoming, key=lambda window: window[0])
    minutes_until = (start - now).total_seconds() / 60.0
    return {
        "next_storm_start": start.isoformat(),
        "next_storm_end": end.isoformat(),
        "minutes_until": round(minutes_until, 3),
        "simulated": True,
    }


@app.get("/raw-bytes")
def raw_bytes() -> dict[str, Any]:
    runtime = get_runtime()
    engine = runtime.engine
    return {
        "ts": datetime.now(UTC).isoformat(),
        "raw_bytes": engine.raw_bytes,
        "raw_samples": engine.raw_samples,
        "messages_sent": engine.messages_sent,
        "lane": "MACHINE",
        "note": "bytes a gateway streaming raw samples would put on the wire",
    }


@app.post("/scenario")
def start_scenario(body: ScenarioRequest) -> dict[str, Any]:
    runtime = get_runtime()
    try:
        spec = runtime.engine.start_scenario(body.name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=400, detail=f"scenario references unknown asset {exc}"
        ) from exc
    if body.restart_clock:
        runtime.engine.clock.reset(start_ts=runtime.engine.generator.start_ts)
    return {
        "started": spec.name,
        "covers": list(spec.covers),
        "clock": runtime.engine.clock.snapshot(),
    }


@app.post("/clock")
def clock_control(body: ClockRequest) -> dict[str, Any]:
    runtime = get_runtime()
    try:
        runtime.engine.clock.apply(body.action, speed=body.speed, days=body.days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.action == "fast_forward":
        # Generate every skipped tick now. The scheduler only generates while
        # the clock plays, so a fast-forward on a paused clock (the demo
        # autopilot pauses on purpose) would otherwise move the clock but leave
        # the edge with no readings for the days it skipped.
        runtime.engine.advance_to(runtime.engine.clock.now)
    payload = runtime.engine.clock.snapshot()
    payload["action"] = body.action
    return payload


@app.post("/link")
def link_control(body: LinkRequest) -> dict[str, Any]:
    runtime = get_runtime()
    try:
        runtime.engine.set_link(body.node_id, body.state)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"unknown node {body.node_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"node_id": body.node_id, "state": body.state}


@app.post("/repair")
def repair(body: RepairRequest) -> dict[str, Any]:
    """FR-SIM-10: remove the injected fault from data generated after this call."""
    runtime = get_runtime()
    result = runtime.engine.repair(body.asset_id)
    return {
        "asset_id": result["asset_id"],
        "repair_ts": result["repair_ts"].isoformat(),
        "faults_removed": result["faults_removed"],
    }


@app.post("/reset")
def reset() -> dict[str, Any]:
    runtime = get_runtime()
    runtime.engine.reset()
    return runtime.engine.state()


# ---------------------------------------------------------------------------
# WebSocket stream
# ---------------------------------------------------------------------------


def _envelope(message: dict[str, Any]) -> dict[str, Any]:
    """Wrap a message as ``{"v": 1, "type": <kind>, "data": <v1 payload>}``.

    The envelope is transport metadata only: ``data`` stays the untouched v1
    schema, so no scenario name, fault kind or ground truth can ride along
    (TR-ARC-04, TR-SEC-08, EIR-08).
    """
    return {"v": 1, "type": message["kind"], "data": message["payload"]}


def _next_cursor(engine: SimEngine, sent_tick: int) -> int:
    """Return the cursor a stream client should read from next.

    A reset clears the backlog and restarts tick indices from zero (FR-SIM-10).
    A cursor captured before that reset would never match a newer tick again, so
    the stream would spin forever sending nothing — and because the socket stays
    open the edge would see no disconnect and never reconnect. During normal
    playback ``buffered_tick`` only grows, so the guard never fires spuriously.
    """
    if engine.buffered_tick < sent_tick:
        return engine.buffered_tick - 1
    return sent_tick


@app.websocket("/stream")
async def stream(websocket: WebSocket) -> None:
    """Send RawReading, RawSurgeEvent, Strike and NodeHeartbeat as JSON (TR-ARC-03).

    Each frame is ``{"v": 1, "type": ..., "data": {...}}``; ``data`` carries only
    v1 schema fields: no scenario name, no fault kind, no ground truth
    (TR-ARC-04, TR-SEC-08, EIR-08).
    """
    await websocket.accept()
    runtime = get_runtime()
    engine = runtime.engine
    sent_tick = engine.buffered_tick - 1  # start with the tick that is ready now
    try:
        while True:
            sent_tick = _next_cursor(engine, sent_tick)
            pending = engine.pending_ticks(sent_tick)
            if not pending:
                await asyncio.sleep(SCHEDULER_RESOLUTION_S)
                continue
            for _, message in pending:
                await websocket.send_text(json.dumps(_envelope(message), default=str))
            # The last tick actually sent: ticks generated while sending are read next.
            sent_tick = pending[-1][0]
    except WebSocketDisconnect:
        return
    except RuntimeError:
        return


__all__ = ["app", "build_runtime", "get_runtime", "lifespan"]
