"""Shared fixtures for the simulator unit tests (short runs keep the suite fast)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from backend.app.config import load_config
from backend.sim.generator import Generator, SimConfig
from backend.sim.streamer import SimEngine

START = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday
TEST_DAYS = 3  # short runs keep the suite fast (TR-QA-02)


@pytest.fixture(scope="session")
def app_config() -> Any:
    return load_config()


@pytest.fixture()
def sim_config(app_config: Any) -> SimConfig:
    base = SimConfig.from_app_config(app_config)
    return SimConfig(**{**base.__dict__, "days": TEST_DAYS})


@pytest.fixture()
def generator(sim_config: SimConfig, app_config: Any) -> Generator:
    return Generator(sim_config, start_ts=START, app_config=app_config)


class RecordingGroundTruth:
    """Collects ground-truth calls in memory instead of writing the SQLite store (FR-SIM-09)."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> None:
        self.records.append(kwargs)


@pytest.fixture()
def ground_truth() -> RecordingGroundTruth:
    return RecordingGroundTruth()


@pytest.fixture()
def engine(sim_config: SimConfig, app_config: Any, ground_truth: RecordingGroundTruth) -> SimEngine:
    return SimEngine(
        sim_config,
        app_config=app_config,
        start_ts=START,
        ground_truth_recorder=ground_truth,
    )


def readings_by_asset(messages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {m["payload"]["asset_id"]: m["payload"] for m in messages if m["kind"] == "RawReading"}


def tick_messages(engine: SimEngine, index: int) -> list[dict[str, Any]]:
    return engine.generate_tick(index)
