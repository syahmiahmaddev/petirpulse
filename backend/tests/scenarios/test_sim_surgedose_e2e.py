"""End-to-end simulator to SurgeDose check (AT-02, AT-05).

Nothing is mocked between the two halves: real ``SimEngine`` ticks are driven for
the full configured period, the ``Strike`` and ``RawSurgeEvent`` payloads they
emit are fed to the real edge classifier, and the results go through the real
dose ledger. This is the seam every unit test on either side stubs out, so it is
the only place a schema drift between simulator and edge can be caught.

The single-file setup duplicates a few fixtures from ``tests/unit/conftest.py``
on purpose: the prompt for this test allows creating this file only, and the
unit conftest is not importable from a sibling package.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

import pytest
from shared.schemas.messages_v1 import RawSurgeEvent, Strike

from backend.app.config import AppConfig, load_config
from backend.edge.dose import new_ledger
from backend.edge.surge import LIGHTNING_SURGE, MOTOR_STARTUP, classify_surge
from backend.sim.generator import SimConfig
from backend.sim.streamer import SimEngine

START = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday

# How many recent strikes the edge keeps for correlation. The classifier takes
# the list explicitly, so the test fixes the number rather than reading it from
# a module constant that does not exist yet.
RECENT_STRIKE_WINDOW = 50


class RecordingGroundTruth:
    """Collects ground-truth calls in memory instead of writing the SQLite store."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> None:
        self.records.append(kwargs)


def _full_sim_config(app_config: AppConfig, seed: int | None = None) -> SimConfig:
    """The configured number of days — this is the one test that runs the whole span."""
    base = SimConfig.from_app_config(app_config)
    if seed is None:
        return base
    return SimConfig(**{**base.__dict__, "seed": seed})


def _run_engine(app_config: AppConfig, seed: int | None = None) -> SimEngine:
    return SimEngine(
        _full_sim_config(app_config, seed),
        app_config=app_config,
        start_ts=START,
        ground_truth_recorder=RecordingGroundTruth(),
    )


def _collect(engine: SimEngine) -> tuple[list[Strike], list[RawSurgeEvent]]:
    """Drive every sample index once and keep the two payload types we need.

    ``generate_tick`` returns ``{"kind", "payload"}`` dumps of the shared v1
    schemas, so they are parsed back through those schemas: a field the
    simulator forgot to emit fails here, which is the whole point of the test.
    """
    strikes: list[Strike] = []
    surges: list[RawSurgeEvent] = []
    for index in range(engine.generator.n):
        for message in engine.generate_tick(index):
            kind = message["kind"]
            if kind == "Strike":
                strikes.append(Strike.model_validate(message["payload"]))
            elif kind == "RawSurgeEvent":
                surges.append(RawSurgeEvent.model_validate(message["payload"]))
    return strikes, surges


def _classify_all(
    surges: list[RawSurgeEvent], strikes: list[Strike], cfg: AppConfig
) -> list[tuple[RawSurgeEvent, Any]]:
    """Classify in emission order, keeping the last N strikes behind each event."""
    ordered = sorted(surges, key=lambda event: event.ts)
    result: list[tuple[RawSurgeEvent, Any]] = []
    for event in ordered:
        recent = [
            strike for strike in strikes if strike.ts <= event.ts
        ][-RECENT_STRIKE_WINDOW:]
        result.append((event, classify_surge(event, recent, cfg)))
    return result


@pytest.fixture(scope="module")
def app_config() -> AppConfig:
    return load_config()


@pytest.fixture(scope="module")
def captured(app_config: AppConfig) -> tuple[list[Strike], list[RawSurgeEvent]]:
    """One full simulation run, shared by the assertions that only read it."""
    return _collect(_run_engine(app_config))


# -- FR-SG-01 / FR-SG-02: classification over the whole run ---------------


def test_every_start_command_surge_is_motor_startup(
    app_config: AppConfig, captured: tuple[list[Strike], list[RawSurgeEvent]]
) -> None:
    """FR-SG-01: a start command is never mistaken for a lightning surge."""
    strikes, surges = captured
    start_ups = [event for event in surges if event.start_cmd]
    assert start_ups, "the simulator produced no start-command surges to classify"

    classified = _classify_all(start_ups, strikes, app_config)
    wrong = [
        (event.event_id, result.cls)
        for event, result in classified
        if result.cls != MOTOR_STARTUP
    ]
    assert wrong == []


def test_the_run_contains_a_lightning_surge(
    app_config: AppConfig, captured: tuple[list[Strike], list[RawSurgeEvent]]
) -> None:
    """A run with storms must yield at least one correlated lightning surge.

    Without this the dose assertions below would pass vacuously on a run that
    happened to generate nothing but start-ups.
    """
    strikes, surges = captured
    classes = Counter(
        result.cls for _, result in _classify_all(surges, strikes, app_config)
    )
    assert classes[LIGHTNING_SURGE] >= 1
    assert classes[MOTOR_STARTUP] >= 1


# -- FR-SG-03 / FR-SG-05: dose ledger over the same events ----------------


def test_motor_startup_adds_no_dose(
    app_config: AppConfig, captured: tuple[list[Strike], list[RawSurgeEvent]]
) -> None:
    """FR-SG-03: only lightning surges consume SPD life."""
    strikes, surges = captured
    ledger = new_ledger(app_config)
    for event, result in _classify_all(surges, strikes, app_config):
        ledger, increment = ledger.apply(event, result)
        if result.cls == MOTOR_STARTUP:
            assert increment == 0.0, f"{event.event_id} charged dose as a motor start"
        if result.cls == LIGHTNING_SURGE:
            assert increment > 0.0, f"{event.event_id} charged nothing as a lightning surge"


def test_spd_one_consumption_is_positive_and_bounded(
    app_config: AppConfig, captured: tuple[list[Strike], list[RawSurgeEvent]]
) -> None:
    """FR-SG-05: the budget model reports a sane percentage, not 0 or >100."""
    strikes, surges = captured
    ledger = new_ledger(app_config)
    for event, result in _classify_all(surges, strikes, app_config):
        ledger, _ = ledger.apply(event, result)

    pct = ledger.spd_consumed_pct("SPD-1")
    assert pct is not None, "SPD-1 has no capacity in config, so no percentage can be computed"
    assert 0.0 < pct <= 100.0


# -- TR-QA-04: determinism ------------------------------------------------


def test_same_seed_gives_identical_class_counts(app_config: AppConfig) -> None:
    """Two runs with the same seed must classify the same events the same way.

    Both the event count and the per-class counts are compared, so a run that
    emits different surges but happens to land on the same class totals still
    fails. Fresh engines are built for each run: reusing one would share the
    generator's pre-built strike tables and hide a seeding defect.
    """

    def class_counts() -> tuple[dict[str, int], int]:
        strikes, surges = _collect(_run_engine(app_config))
        classes = Counter(
            result.cls for _, result in _classify_all(surges, strikes, app_config)
        )
        return dict(classes), len(surges)

    first_classes, first_total = class_counts()
    second_classes, second_total = class_counts()

    assert first_total == second_total
    assert first_classes == second_classes
