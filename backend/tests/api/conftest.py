"""Fixtures for Core API tests: a real app over an in-memory database."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api import trials as trials_api
from backend.app.db import Base, get_session
from backend.app.main import app
from backend.app.models import (
    Asset,
    DoseState,
    Issue,
    ReadingSummaryModel,
    Sensor,
    SurgeEventModel,
)
from backend.app.trial import orchestrator
from backend.app.trial.llm.mock import MockLLMProvider

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


READINGS = 24


@pytest.fixture()
def session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        yield db


@pytest.fixture()
def issue(session: Session) -> Issue:
    """One triable issue: asset, sensor, readings, surge history and dose."""
    session.add(
        Asset(
            id="CH-1",
            name="Chiller 1",
            type="chiller",
            criticality=0.9,
            age_years=12,
            rated_kw=350,
            spd_id="SPD-1",
        )
    )
    session.add(
        Sensor(
            id="S-CH-1-POWER",
            asset_id="CH-1",
            type="power_kw",
            node_id="node-ch1",
            min=0,
            max=500,
            trust="SUSPECT",
            trust_reasons=["single channel gap"],
        )
    )
    # One day of hourly readings: enough evidence for an automatic decision.
    for index in range(READINGS):
        ts = NOW - timedelta(hours=READINGS - index)
        session.add(
            ReadingSummaryModel(
                asset_id="CH-1",
                ts=ts,
                source_ts=ts,
                power=300.0 + index,
                expected=300.0,
                residual=float(index),
            )
        )
    session.add(
        SurgeEventModel(
            asset_id="CH-1",
            ts=NOW - timedelta(days=2),
            peak_v=3600.0,
            rise_us=4.0,
            duration_us=85.0,
            energy_j=460.0,
            start_cmd=False,
            surge_class="LIGHTNING_SURGE",
            dose_increment=2.5,
        )
    )
    session.add(DoseState(asset_id="CH-1", dose=2.5, spd_consumed_pct=42.0, updated_at=NOW))
    record = Issue(
        asset_id="CH-1",
        kind="DRIFT",
        failure_risk=0.8,
        tenant_impact=0.9,
        energy_waste=0.4,
        score=0.75,
        excess_kw=28.0,
        time_left_low=20,
        time_left_high=30,
        created_at=NOW,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


@pytest.fixture()
def client(session: Session) -> Generator[TestClient, None, None]:
    """App wired to the test session; no lifespan, no writes to data/."""

    def override_session() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_session] = override_session
    orchestrator._default_limiter.cache_clear()
    trials_api._in_flight.clear()
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()
        trials_api._in_flight.clear()
        orchestrator._default_limiter.cache_clear()


@pytest.fixture(autouse=True)
def mock_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Batch 4 tests never need a real API key (TR-AI-09).

    The API builds its provider through ``build_provider``; here it returns a
    scripted mock whose Judge verdict matches the seeded packet. Nothing in
    this package touches the network.
    """
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    verdict = {
        "cause": "LIGHTNING_DAMAGE",
        "confidence": 0.8,
        "priority": "HIGH",
        "reason": "A lightning surge damaged the asset (E1).",
        "actions": ["Inspect the SPD and controller board."],
        "time_left_days": [20, 30],
        "needs_human_confirmation": False,
    }
    monkeypatch.setattr(
        trials_api,
        "build_provider",
        lambda _cfg: MockLLMProvider(responses={"JUDGE": [verdict]}),
    )
