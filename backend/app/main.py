"""PetirPulse Core API entrypoint (port 8000, TR-ARC-01, TR-OBS-04)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.errors import register_error_handlers
from backend.app.api.issues import router as issues_router
from backend.app.api.storm import router as storm_router
from backend.app.api.trials import router as trials_router
from backend.app.api.work_orders import router as work_orders_router
from backend.app.config import load_config
from backend.app.db import init_db
from backend.app.ws.issues import router as issues_ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


def create_app() -> FastAPI:
    cfg = load_config()
    application = FastAPI(
        title="PetirPulse Core API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.api.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_error_handlers(application)
    application.include_router(trials_router)
    application.include_router(issues_router)
    application.include_router(work_orders_router)
    application.include_router(storm_router)
    application.include_router(issues_ws_router)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "core"}

    return application


app = create_app()
