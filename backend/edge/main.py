"""PetirPulse Edge Service entrypoint (port 8001, TR-ARC-01, TR-ARC-02, TR-AI-01).

The edge service runs as a separate OS process. It connects to the simulator
stream, runs SensorDoctor, ChillerSense, the surge classifier and the dose ledger
over every message, and sends only summaries and event records to the core API
(EIR-05, EIR-08). It NEVER calls an LLM and never reads ground truth.

It also keeps working with no internet: undelivered messages wait in the outbox
and go out, with their original timestamps, when the core is reachable again
(TR-NET-05, NFR-REL-01).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import websockets
from fastapi import FastAPI

from backend.app.config import load_config
from backend.edge.client import CoreClient, fetch_json
from backend.edge.engine import EdgeEngine

logger = logging.getLogger("petirpulse.edge")

RECONNECT_MIN_S = 1.0
RECONNECT_MAX_S = 15.0
RAW_BYTES_POLL_S = 5.0
FLUSH_INTERVAL_S = 2.0
DOSE_STATE_PATH = "/internal/edge/dose-state"


def sim_base_url() -> str:
    return (os.getenv("SIM_URL") or load_config().env.sim_url).rstrip("/")


def core_base_url() -> str:
    return (os.getenv("CORE_API_URL") or load_config().env.core_api_url).rstrip("/")


class EdgeRuntime:
    """Owns the engine and the core client so ``/state`` can report on them."""

    def __init__(self) -> None:
        cfg = load_config()
        self.engine = EdgeEngine(cfg)
        self.http = httpx.AsyncClient(base_url=core_base_url(), timeout=5.0)
        self.client = CoreClient(self.http)

    async def close(self) -> None:
        await self.http.aclose()


RUNTIME: EdgeRuntime | None = None


def get_runtime() -> EdgeRuntime:
    global RUNTIME
    if RUNTIME is None:
        RUNTIME = EdgeRuntime()
    return RUNTIME


async def _seed_dose(runtime: EdgeRuntime) -> None:
    """Start from the dose the core already holds (FR-SG-04)."""
    state = await fetch_json(runtime.http, DOSE_STATE_PATH)
    if not state:
        return
    assets = {k: float(v) for k, v in (state.get("assets") or {}).items()}
    spds = {k: float(v) for k, v in (state.get("spds") or {}).items()}
    runtime.engine.seed_dose(assets, spds)
    logger.info("seeded dose for %d assets and %d SPDs from the core", len(assets), len(spds))


async def _poll_raw_bytes(runtime: EdgeRuntime) -> None:
    """Keep the simulator's raw-byte counter for the reduction figure (FR-NET-02)."""
    sim = httpx.AsyncClient(base_url=sim_base_url(), timeout=2.0)
    try:
        while True:
            payload = await fetch_json(sim, "/raw-bytes")
            if payload and payload.get("raw_bytes") is not None:
                runtime.engine.counters.raw_bytes = int(payload["raw_bytes"])
            await asyncio.sleep(RAW_BYTES_POLL_S)
    finally:
        await sim.aclose()


async def _deliver(runtime: EdgeRuntime, messages: list[tuple[str, dict]]) -> None:
    for message_type, payload in messages:
        runtime.engine.counters.count(message_type, payload)
        runtime.client.queue(message_type, payload)
    await runtime.client.flush()


async def _flush_loop(runtime: EdgeRuntime) -> None:
    """Keep trying the outbox even while the simulator sends nothing."""
    while True:
        await runtime.client.flush()
        await asyncio.sleep(FLUSH_INTERVAL_S)


async def _consume(runtime: EdgeRuntime) -> None:
    """Read the simulator stream; reconnect with backoff when it drops (TR-NET-05)."""
    url = f"{sim_base_url()}/stream".replace("http://", "ws://").replace("https://", "wss://")
    delay = RECONNECT_MIN_S
    while True:
        try:
            async with websockets.connect(url, max_queue=None) as socket:
                logger.info("connected to simulator stream %s", url)
                delay = RECONNECT_MIN_S
                async for raw in socket:
                    try:
                        messages = runtime.engine.handle(json.loads(raw))
                    except (ValueError, TypeError, KeyError) as exc:
                        # One bad frame must not stop the stream: log it, skip it.
                        logger.warning("skipping an unreadable stream frame (%s)", exc)
                        continue
                    await _deliver(runtime, messages)
        except (websockets.WebSocketException, OSError, ValueError) as exc:
            logger.warning("simulator stream lost (%s); reconnecting in %.0fs", exc, delay)
            await asyncio.sleep(delay)
            delay = min(RECONNECT_MAX_S, delay * 2)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # Every edge message is one HTTP request; a log line per request would bury
    # everything else (and slow the stream down).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    runtime = get_runtime()
    tasks = [
        asyncio.create_task(_seed_dose(runtime)),
        asyncio.create_task(_poll_raw_bytes(runtime)),
        asyncio.create_task(_flush_loop(runtime)),
        asyncio.create_task(_consume(runtime)),
    ]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.close()


app = FastAPI(title="PetirPulse Edge Service", version="0.2.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "edge"}


@app.get("/state")
def state() -> dict:
    """Edge diagnostics: trained baselines, buffers and the byte counters."""
    runtime = get_runtime()
    engine = runtime.engine
    return {
        "trained_assets": sorted(a for a, t in engine.chillers.items() if t.is_trained),
        "outbox": len(runtime.client.outbox),
        "outbox_dropped": runtime.client.outbox.dropped,
        "sent": runtime.client.sent,
        "failed": runtime.client.failed,
        "rejected": runtime.client.rejected,
        "raw_bytes": engine.counters.raw_bytes,
        "summary_bytes": engine.counters.summary_bytes,
        "reduction_pct": engine.counters.reduction_pct(),
        "messages_by_type": dict(engine.counters.by_type),
        "storm_active": engine.storm.is_active,
        "storms_closed": engine.storm_summaries,
    }


__all__ = ["app", "get_runtime", "lifespan"]
