"""FR-SIM-01, FR-SIM-02, FR-SIM-06, TR-DAT-02: generator shape, physics, determinism."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import timedelta

import pytest

from backend.sim.generator import SIM_DEFAULTS, Generator, SimConfig


def _digest(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def test_readings_cover_every_asset_every_hour(engine) -> None:
    """FR-SIM-01: one reading per asset per hour for the configured days."""
    messages = engine.generate_tick(10)
    asset_ids = {m["payload"]["asset_id"] for m in messages if m["kind"] == "RawReading"}
    assert asset_ids == {"CH-1", "PU-1", "PU-2", "SB-1"}
    assert engine.generator.n == engine.config.days * 24
    gaps = {engine.generator.timestamps[i + 1] - engine.generator.timestamps[i] for i in range(20)}
    assert gaps == {timedelta(minutes=engine.config.interval_minutes)}


def test_each_asset_streams_on_its_own_node(engine) -> None:
    """FR-NET-04: own node when configured (PU-2 -> node-pu2), kind fallback otherwise."""
    nodes = engine.generator.node_assets
    assert nodes["node-pu2"] == ["PU-2"]
    assert nodes["node-pu1"] == ["PU-1"]
    readings = {
        m["payload"]["asset_id"]: m["payload"]["node_id"]
        for m in engine.generate_tick(10)
        if m["kind"] == "RawReading"
    }
    assert readings == {
        "CH-1": "node-ch1",
        "PU-1": "node-pu1",
        "PU-2": "node-pu2",
        "SB-1": "node-sb1",
    }


def test_context_has_daily_cycle_and_inputs(engine, generator) -> None:
    """FR-SIM-02: outdoor temperature peaks in the afternoon, occupancy on weekday days."""
    gen = engine.generator
    readings = [m["payload"] for m in engine.generate_tick(20) if m["kind"] == "RawReading"]
    assert all(p["outdoor_temp_c"] is not None and p["occupancy"] is not None for p in readings)
    assert all("ts" in p for p in readings)

    hours = [ts.hour for ts in gen.timestamps[:24]]
    temps = list(gen.outdoor_temp_c[:24])
    peak_hour = hours[temps.index(max(temps))]
    assert 13 <= peak_hour <= 17, f"outdoor peak at {peak_hour}:00"

    # START is a Monday: 09:00-17:00 busy, 03:00 quiet.
    daytime = gen.occupancy[9:18].mean()
    night = gen.occupancy[2:6].mean()
    assert daytime > 0.7 > night
    # A whole simulated week: Saturday and Sunday daytime must be far quieter.
    week = Generator(
        SimConfig(**{**generator.config.__dict__, "days": 7}),
        start_ts=generator.start_ts,
        app_config=generator.app_config,
    )
    saturday = [i for i, wd in enumerate(week.weekday) if wd == 5 and 9 <= week.hour_of_day[i] < 18]
    weekday = [i for i, wd in enumerate(week.weekday) if wd == 2 and 9 <= week.hour_of_day[i] < 18]
    assert week.occupancy[saturday].mean() < 0.2
    assert week.occupancy[weekday].mean() > 0.7


def test_current_consistent_with_power_through_power_factor(engine) -> None:
    """FR-SIM-01: I = P / (sqrt(3) * U * pf) within the SensorDoctor tolerance."""
    payloads = [m["payload"] for m in engine.generate_tick(30) if m["kind"] == "RawReading"]
    for payload in payloads:
        expected = (
            payload["power_kw"]
            * 1000
            / (math.sqrt(3) * payload["voltage_v"] * engine.config.power_factor)
        )
        assert payload["current_a"] == pytest.approx(expected, rel=0.01)
        assert 360 <= payload["voltage_v"] <= 440


def test_same_seed_is_byte_identical(generator, sim_config, app_config) -> None:
    """FR-SIM-06, TR-DAT-02: identical seed, identical bytes."""
    other = Generator(sim_config, start_ts=generator.start_ts, app_config=app_config)
    rows_a = [generator.readings[a].power_kw.tolist() for a in generator.readings]
    rows_b = [other.readings[a].power_kw.tolist() for a in other.readings]
    assert _digest(rows_a) == _digest(rows_b)
    assert [s.strike_id for s in generator.strikes] == [s.strike_id for s in other.strikes]
    assert [(s.ts, s.peak_v) for s in generator.surges] == [(s.ts, s.peak_v) for s in other.surges]


def test_different_seed_changes_output(generator, sim_config, app_config) -> None:
    """FR-SIM-06: a different seed must give different data."""
    other = Generator(
        SimConfig(**{**sim_config.__dict__, "seed": sim_config.seed + 1}),
        start_ts=generator.start_ts,
        app_config=app_config,
    )
    assert generator.readings["CH-1"].power_kw.tolist() != other.readings["CH-1"].power_kw.tolist()


def test_no_global_random_source_is_used() -> None:
    """FR-SIM-06: only numpy Generator instances, never the global RNG."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "backend" / "sim"
    offenders = [
        p.name
        for p in root.rglob("*.py")
        if "numpy.random.seed(" in p.read_text() or "\nimport random" in p.read_text()
    ]
    assert offenders == []


def test_tuning_defaults_are_all_marked_proposed() -> None:
    """TR-ARC-06: every new tuning number is a reported config proposal."""
    source = (
        __import__("pathlib").Path(__file__).resolve().parents[3] / "backend/sim/generator.py"
    ).read_text()
    block = source.split("SIM_DEFAULTS: dict[str, Any] = {", 1)[1].split("\n}", 1)[0]
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith('"') and ":" in stripped:
            assert "proposed" in stripped, f"missing # proposed marker: {stripped}"
    assert SIM_DEFAULTS
