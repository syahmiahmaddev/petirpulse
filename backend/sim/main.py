"""PetirPulse Simulator Service entrypoint (port 8002, TR-ARC-01, TR-OBS-04)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.sim.ground_truth import init_ground_truth_db


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_ground_truth_db()
    yield


app = FastAPI(title="PetirPulse Simulator Service", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "simulator"}
