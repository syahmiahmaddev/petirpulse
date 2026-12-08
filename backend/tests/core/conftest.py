"""Fixtures for the core API tests (TR-QA-02).

The application is the real ``create_app()`` with every router mounted. Only two
dependencies are swapped: the database session (a throwaway SQLite file, never
the developer's database) and the HTTP client that reaches the simulator (an
``httpx.MockTransport``). Nothing here touches the network.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from backend.app.api import work_orders as work_orders_api
from backend.app.config import AppConfig, load_config
from backend.app.db import Base, get_session
from backend.app.main import create_app


class FakeSimulator:
    """Answers the simulator endpoints the core calls, and records what it got."""

    def __init__(self) -> None:
        self.repairs: list[dict[str, Any]] = []
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repair":
            self.repairs.append(json.loads(request.content))
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "nope"})
            return httpx.Response(
                200, json={"asset_id": self.repairs[-1]["asset_id"], "faults_removed": 1}
            )
        return httpx.Response(404, json={"error": "not found"})

    def client(self) -> httpx.Client:
        return httpx.Client(base_url="http://sim.test", transport=httpx.MockTransport(self.handler))


@pytest.fixture(scope="session")
def cfg() -> AppConfig:
    return load_config()


@pytest.fixture()
def fake_sim() -> FakeSimulator:
    return FakeSimulator()


@pytest.fixture()
def session_factory(tmp_path: Any) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(f"sqlite:///{tmp_path / 'core-test.db'}", future=True)

    @event.listens_for(engine, "connect")
    def _fast_commits(dbapi_connection: Any, _record: Any) -> None:
        # Write-ahead logging so the acceptance run (thousands of committed
        # messages) does not wait on a disk sync per request. The database is a
        # throwaway file; nothing under test depends on the journal mode.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def build_core_app(
    factory: sessionmaker[Session], sim: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> FastAPI:
    """The real app on a throwaway database.

    The lifespan seeds assets through ``SessionLocal``; pointed at the test
    factory it seeds the test database, and the developer's database is never
    opened (``init_db`` would create tables there).
    """
    import backend.app.db as db_module
    import backend.app.main as main_module

    monkeypatch.setattr(main_module, "init_db", lambda: None)
    monkeypatch.setattr(db_module, "SessionLocal", factory)
    app = create_app()

    def _session() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[work_orders_api.sim_http_client] = sim.client
    return app


@pytest.fixture()
def client(
    session_factory: sessionmaker[Session], fake_sim: FakeSimulator, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    app = build_core_app(session_factory, fake_sim, monkeypatch)
    with TestClient(app) as test_client:
        yield test_client


def post_edge(client: TestClient, message_type: str, payload: dict[str, Any]) -> Any:
    return client.post(f"/internal/edge/{message_type}", json=payload)


def summary(
    asset_id: str, ts: str, power: float, residual: float | None, **extra: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "asset_id": asset_id,
        "ts": ts,
        "source_ts": ts,
        "power": power,
        "expected": None if residual is None else power - residual,
        "residual": residual,
        "startup_flag": False,
        "trust": {"power_kw": "TRUSTED"},
    }
    payload.update(extra)
    return payload


def candidate(
    asset_id: str = "CH-1", excess_kw: float = 25.0, kind: str = "DRIFT", **extra: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "asset_id": asset_id,
        "kind": kind,
        "window_start": "2026-01-21T00:00:00Z",
        "window_end": "2026-01-24T00:00:00Z",
        "excess_kw": excess_kw,
        "residual_stats": {"sigma": 2.1},
        "trend": 2.5,
        "time_left_low": 10.0,
        "time_left_high": 14.0,
    }
    payload.update(extra)
    return payload


def surge(
    event_id: str = "SRG-1", asset_id: str = "CH-1", dose_increment: float = 12.0
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "asset_id": asset_id,
        "ts": "2026-01-05T16:00:01Z",
        "peak_v": 3000.0,
        "rise_us": 5.0,
        "duration_us": 80.0,
        "energy_j": 400.0,
        "start_cmd": False,
        "class": "LIGHTNING_SURGE",
        "dose_increment": dose_increment,
    }
