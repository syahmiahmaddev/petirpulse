"""PetirPulse Core API entrypoint (port 8000, TR-ARC-01, TR-OBS-04).

Mounts every router, the consistent error object (TR-INT-01), CORS from config
and the three WebSocket channels. OpenAPI is served at ``/docs``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import (
    assets,
    demo,
    ingest,
    issues,
    ledger,
    maintenance,
    network,
    sim,
    storm,
    trials,
    work_orders,
)
from backend.app.config import load_config
from backend.app.db import init_db
from backend.app.errors import register_exception_handlers
from backend.app.events import HUB
from backend.app.repositories import ops
from backend.app.ws import issues as ws_issues
from backend.app.ws import network as ws_network
from backend.app.ws import stream as ws_stream

logger = logging.getLogger("petirpulse.core")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    cfg = load_config()
    from backend.app.db import SessionLocal

    created = 0
    try:
        with SessionLocal() as session:
            created = ops.seed_assets(session, cfg)
    except Exception:
        logger.exception("asset seeding failed")
    if created:
        logger.info("seeded %d assets from configuration", created)
    # The hub needs the loop the WebSocket sockets live on.
    HUB.bind()
    yield


def create_app() -> FastAPI:
    cfg = load_config()
    application = FastAPI(
        title="PetirPulse Core API",
        version="0.3.0",
        lifespan=lifespan,
    )
    extra_origins = [
        o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()
    ]
    allow_origins = list(dict.fromkeys([*cfg.api.cors_origins, *extra_origins]))
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_origin_regex=r"^https://.*\.vercel\.app$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(application)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "core"}

    for router in (
        maintenance.router,
        ingest.router,
        assets.router,
        issues.router,
        trials.router,
        work_orders.router,
        storm.router,
        ledger.router,
        network.router,
        sim.router,
        demo.router,
        ws_stream.router,
        ws_issues.router,
        ws_network.router,
    ):
        application.include_router(router)

    return application


app = create_app()
