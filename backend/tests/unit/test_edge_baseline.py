"""ChillerSense baseline and drift tests (FR-CS-01..08, TR-QA-01).

Synthetic series pin the arithmetic; simulator data proves the behaviour the
acceptance scenarios depend on: no candidate on clean data or a hot afternoon,
candidates for injected drift and rising vibration.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shared.schemas.messages_v1 import RawReading

from backend.app.config import AppConfig, load_config
from backend.edge.baseline import ChillerSenseTracker, features_for, fit_baseline, project_time_left
from backend.sim.generator import SimConfig
from backend.sim.streamer import SimEngine

T0 = datetime(2026, 1, 5, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest.fixture(scope="module")
def cfg() -> AppConfig:
    return load_config()


def synthetic(hour: int, excess: float = 0.0, vibration: float = 1.5) -> RawReading:
    """A chiller reading with a daily load cycle the model can learn."""
    occupancy = 0.85 if 8 <= hour % 24 < 18 else 0.1
    temperature = 27.5 + 4.5 * math.cos(2 * math.pi * (hour % 24 - 15) / 24)
    power = 40.0 + 220.0 * occupancy + 3.0 * (temperature - 27.5) + excess
    return RawReading(
        asset_id="CH-1",
        node_id="node-ch1",
        ts=T0 + hour * HOUR,
        source_ts=T0 + hour * HOUR,
        power_kw=round(power, 3),
        voltage_v=400.0,
        current_a=round(power * 1000.0 / (3.0**0.5 * 400.0 * 0.9), 2),
        vibration_mm_s=vibration,
        temp_c=30.5,
        outdoor_temp_c=round(temperature, 2),
        occupancy=occupancy,
    )


def run_series(
    cfg: AppConfig,
    hours: int,
    excess_from: int | None = None,
    excess: float = 60.0,
    ramp_kw_per_day: float = 0.0,
) -> list[Any]:
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    candidates = []
    for hour in range(hours):
        injected = 0.0
        if excess_from is not None and hour >= excess_from:
            injected = excess + ramp_kw_per_day * ((hour - excess_from) // 24)
        candidates.extend(tracker.feed(synthetic(hour, injected), True).candidates)
    return candidates


# -- FR-CS-01 baseline -------------------------------------------------------


def test_baseline_trains_on_the_first_training_days_then_predicts(cfg: AppConfig) -> None:
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    days = cfg.chillersense.training_days
    for hour in range(days * 24):
        assert tracker.feed(synthetic(hour), True).residual is None
    assert not tracker.is_trained
    result = tracker.feed(synthetic(days * 24), True)
    assert tracker.is_trained
    assert result.residual is not None
    # The training series is noiseless, so the fit is only limited by regularisation.
    assert tracker.model is not None and tracker.model.sigma < 3.0


def test_startup_and_untrusted_readings_never_enter_training_or_residual(cfg: AppConfig) -> None:
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    tracker.feed(synthetic(0, excess=500.0), power_trusted=False)  # UNTRUSTED (FR-SD-06)
    tracker.feed(
        synthetic(1, excess=500.0, vibration=9.0).model_copy(update={"startup_flag": True}), True
    )
    # The training set holds neither the untrusted nor the startup sample.
    assert len(tracker._training) == 0
    tracker2 = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    for hour in range(cfg.chillersense.training_days * 24):
        tracker2.feed(synthetic(hour), True)
    result = tracker2.feed(
        synthetic(cfg.chillersense.training_days * 24, excess=500.0).model_copy(
            update={"startup_flag": True}
        ),
        True,
    )
    # FR-CS-03: a startup hour gets an expectation but no residual.
    assert result.expected is not None
    assert result.residual is None


def test_features_include_lagged_occupancy_and_hour_encoding(cfg: AppConfig) -> None:
    # No history yet: the lagged occupancy is unknown, so the reading cannot be
    # scored (substituting the current value misread the chiller start-up hour).
    assert features_for(synthetic(15), None) is None
    first = features_for(synthetic(15), 0.9)
    assert first is not None and len(first) == 5
    assert first[2] == 0.9
    later = features_for(synthetic(15), 0.1)
    assert later is not None and later[2] == 0.1
    assert abs(first[3] ** 2 + first[4] ** 2 - 1.0) < 1e-9


def test_first_reading_is_never_trained_on_or_scored(cfg: AppConfig) -> None:
    """Regression: an edge that first sees the chiller at its start-up hour must
    still fit a tight baseline and detect the drift that follows."""
    from datetime import UTC, datetime

    from backend.sim.generator import SimConfig
    from backend.sim.streamer import SimEngine

    sim = SimEngine(
        SimConfig.from_app_config(cfg),
        app_config=cfg,
        start_ts=datetime(2026, 1, 5, tzinfo=UTC),
        ground_truth_recorder=lambda **_: None,
    )
    sim.clock.pause()
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    candidates = []
    scenario_at = datetime(2026, 1, 22, 16, 27, 36, tzinfo=UTC)
    # The live simulator starts at the wall-clock hour; 08:00 is the chiller's start-up hour.
    for index in range(8, 720):
        sim.clock.current = sim.generator.timestamps[index]
        if sim.clock.current >= scenario_at and sim.scenario is None:
            sim.start_scenario("drift_after_storm")
        for message in sim.generate_tick(index):
            if message["kind"] != "RawReading" or message["payload"]["asset_id"] != "CH-1":
                continue
            result = tracker.feed(RawReading(**message["payload"]), power_trusted=True)
            candidates.extend(result.candidates)
    assert tracker.model is not None
    assert (
        tracker.model.sigma < cfg.chillersense.failure_threshold_excess_pct / 100.0 * 350.0 / 10.0
    )
    assert [c.kind for c in candidates] == ["DRIFT"]


# -- FR-CS-04 / FR-CS-05 drift rule ------------------------------------------


def test_clean_series_raises_no_candidate(cfg: AppConfig) -> None:
    assert run_series(cfg, 40 * 24) == []


def test_drift_candidate_after_consecutive_exceeding_days(cfg: AppConfig) -> None:
    cs = cfg.chillersense
    fault_hour = cs.training_days * 24 + 48
    candidates = run_series(cfg, 40 * 24, excess_from=fault_hour, ramp_kw_per_day=5.0)
    drift = [c for c in candidates if c.kind == "DRIFT"]
    assert len(drift) == 1, "one candidate per drift episode, not one per reading"
    candidate = drift[0]
    assert candidate.asset_id == "CH-1"
    # FR-CS-07: the mean residual over the three-day window (60, 65, 70 kW).
    assert candidate.excess_kw == pytest.approx(65.0, abs=3.0)
    assert candidate.trend == pytest.approx(5.0, abs=1.0)
    # FR-CS-05: it fires once drift_days consecutive days have qualified.
    assert candidate.window_end >= T0 + (fault_hour + cs.drift_days * 24) * HOUR
    assert candidate.residual_stats["sigma"] < 3.0


def test_a_day_below_the_threshold_resets_the_consecutive_count(cfg: AppConfig) -> None:
    cs = cfg.chillersense
    start = cs.training_days * 24
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=350.0)
    raised = []
    for hour in range(start, start + 6 * 24):
        # Two excess days, one clean day, then two more: never three in a row.
        day = (hour - start) // 24
        excess = 60.0 if day in (0, 1, 3, 4) else 0.0
        raised.extend(tracker.feed(synthetic(hour, excess), True).candidates)
    assert [c.kind for c in raised if c.kind == "DRIFT"] == []


# -- FR-CS-06 vibration -----------------------------------------------------


def test_rising_vibration_raises_a_candidate_after_n_cycles(cfg: AppConfig) -> None:
    cs = cfg.chillersense
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=30.0)
    candidates = []
    for hour in range(cs.training_days * 24 + 96):
        vibration = 1.5 + 0.03 * max(0, hour - cs.training_days * 24 + 48)
        candidates.extend(tracker.feed(synthetic(hour, vibration=vibration), True).candidates)
    kinds = [c.kind for c in candidates]
    assert kinds.count("VIBRATION") == 1
    assert candidates[0].residual_stats["cycles"] == cs.vibration_cycles


def test_flat_vibration_noise_raises_no_candidate(cfg: AppConfig) -> None:
    cs = cfg.chillersense
    tracker = ChillerSenseTracker(cfg=cfg, rated_kw=30.0)
    noise = [0.05, -0.04, 0.06, -0.05, 0.03, -0.06, 0.04, -0.03]
    candidates = []
    for hour in range(cs.training_days * 24 + 240):
        vibration = 1.5 + noise[hour % len(noise)]
        candidates.extend(tracker.feed(synthetic(hour, vibration=vibration), True).candidates)
    assert candidates == []


# -- FR-CS-07 / FR-CS-08 excess and projection -------------------------------


def test_projection_gives_a_bracketing_time_left_range(cfg: AppConfig) -> None:
    # Rising 2 kW a day from 10 kW towards a 70 kW threshold: the crossing is
    # day 30, which is 26 days after day 4.
    means = [10.0 + 2.0 * i for i in range(5)]
    low, high = project_time_left(means, now_day=4.0, threshold_kw=70.0, cfg=cfg)
    assert low is not None and high is not None
    # A perfect line has no scatter, so the range collapses onto the exact day.
    assert low == pytest.approx(26.0)
    assert high == pytest.approx(26.0)


def test_noisy_series_widens_the_time_left_range(cfg: AppConfig) -> None:
    means = [10.0, 13.5, 15.5, 20.5, 21.0]
    low, high = project_time_left(means, now_day=4.0, threshold_kw=70.0, cfg=cfg)
    assert low is not None and high is not None
    # The same rise as above with scatter: the range must bracket a point
    # estimate near 18 days and be visibly wider than the exact case.
    assert low < 18.0 < high
    assert high - low > 1.0


def test_flat_or_falling_trend_gives_no_time_left(cfg: AppConfig) -> None:
    assert project_time_left([5.0, 5.0, 5.0], 2.0, 70.0, cfg) == (None, None)
    assert project_time_left([9.0, 6.0, 3.0], 2.0, 70.0, cfg) == (None, None)
    assert project_time_left([5.0], 0.0, 70.0, cfg) == (None, None)


def test_fit_baseline_reports_training_sigma(cfg: AppConfig) -> None:
    rows = [([float(i), 1.0, 1.0, 0.0, 0.0], 2.0 * i + (0.5 if i % 2 else -0.5)) for i in range(40)]
    model = fit_baseline(rows, cfg)
    assert model.n_samples == 40
    # The alternating +-0.5 noise gives a raw sigma of 0.5. Ridge (alpha 1, 40
    # rows) shrinks the slope by about 2.4 %, which adds a small systematic
    # error and lifts the reported sigma to roughly 0.76.
    assert 0.5 <= model.sigma < 1.0
    assert model.predict([10.0, 1.0, 1.0, 0.0, 0.0]) == pytest.approx(20.0, abs=0.5)


# -- simulator data ----------------------------------------------------------


def simulator_engine(cfg: AppConfig) -> SimEngine:
    sim_config = SimConfig(**{**SimConfig.from_app_config(cfg).__dict__, "days": 30})
    return SimEngine(
        sim_config, app_config=cfg, start_ts=T0, ground_truth_recorder=lambda **_: None
    )


def drive(
    engine: SimEngine, cfg: AppConfig, start_scenario_at_day: tuple[int, str] | None = None
) -> dict[str, list[Any]]:
    trackers = {
        asset_id: ChillerSenseTracker(cfg=cfg, rated_kw=float(asset.rated_kw or 0.0))
        for asset_id, asset in cfg.assets.items()
        if asset.type != "spd"
    }
    candidates: dict[str, list[Any]] = {}
    for index in range(engine.generator.n):
        if start_scenario_at_day and index == start_scenario_at_day[0] * 24:
            engine.clock.fast_forward(days=start_scenario_at_day[0])
            engine.start_scenario(start_scenario_at_day[1])
        for message in engine.generate_tick(index):
            if message["kind"] == "RawReading":
                item = RawReading(**message["payload"])
                for candidate in trackers[item.asset_id].feed(item, True).candidates:
                    candidates.setdefault(item.asset_id, []).append(candidate)
    return candidates


def test_simulator_clean_data_raises_no_candidate(cfg: AppConfig) -> None:
    assert drive(simulator_engine(cfg), cfg) == {}


def test_simulator_hot_afternoon_is_explained_by_the_baseline(cfg: AppConfig) -> None:
    """FR-CS-04: a hot afternoon raises load, not a candidate."""
    assert drive(simulator_engine(cfg), cfg, (0, "hot_afternoon")) == {}


def test_simulator_drift_after_storm_raises_drift_and_vibration_candidates(cfg: AppConfig) -> None:
    """AT-06 edge half: a storm, then excess power on CH-1 and vibration on PU-1."""
    candidates = drive(simulator_engine(cfg), cfg, (15, "drift_after_storm"))
    drift = [c for c in candidates.get("CH-1", []) if c.kind == "DRIFT"]
    vibration = [c for c in candidates.get("PU-1", []) if c.kind == "VIBRATION"]
    assert len(drift) == 1 and len(vibration) == 1
    assert drift[0].excess_kw > 0
    assert drift[0].time_left_low is not None and drift[0].time_left_high is not None
    assert drift[0].time_left_low <= drift[0].time_left_high
    # PU-2 was not injected and must stay quiet.
    assert candidates.get("PU-2", []) == []
