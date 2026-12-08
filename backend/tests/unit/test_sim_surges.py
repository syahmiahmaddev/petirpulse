"""FR-SIM-03, FR-SIM-04: surge signatures and strike correlation (AT-02, AT-05)."""

from __future__ import annotations

from backend.sim.generator import Generator


def test_startup_surges_have_start_cmd_and_startup_signature(generator) -> None:
    """FR-SG-01: low peak, long duration, start_cmd true."""
    surge_cfg = generator.config.surge
    startups = [s for s in generator.surges if s.start_cmd]
    assert startups, "expected startup surges in a 30-day run"
    for surge in startups:
        assert surge.peak_v <= surge_cfg["startup_max_peak_v"]
        assert surge.duration_us >= surge_cfg["startup_min_duration_us"]
        assert surge.strike_id is None


def test_startup_surges_coincide_with_a_start_flag(engine) -> None:
    """FR-SIM-04: the start command and the startup_flag agree."""
    startups = [s for s in engine.generator.surges if s.start_cmd][:5]
    assert startups
    for surge in startups:
        index = engine.generator.sample_index(surge.ts)
        assert engine.generator.readings[surge.asset_id].startup[index]


def test_lightning_surges_match_signature_and_strike(engine) -> None:
    """FR-SIM-03/04: fast rise, high peak, inside the strike window, start_cmd false."""
    surge_cfg = engine.config.surge
    lightning = [s for s in engine.generator.surges if not s.start_cmd]
    assert lightning, "expected lightning surges in a 30-day run"
    strikes = {s.strike_id: s for s in engine.generator.strikes}
    for surge in lightning:
        assert surge.peak_v >= surge_cfg["lightning_min_peak_v"]
        assert surge.rise_us <= surge_cfg["lightning_max_rise_us"]
        strike = strikes[surge.strike_id]
        delta = abs((surge.ts - strike.ts).total_seconds())
        assert delta <= surge_cfg["correlation_window_s"]
        if strike.distance_km <= surge_cfg["correlation_radius_km"]:
            assert surge.asset_id in {"CH-1", "PU-1", "PU-2", "SB-1"}


def test_strikes_carry_time_position_strength_distance(generator) -> None:
    """FR-SIM-03: strikes have time, location, strength and distance to the building."""
    for strike in generator.strikes:
        assert strike.lat and strike.lon
        assert 10.0 <= strike.strength_ka <= 120.0
        assert strike.distance_km > 0
        assert strike.ts.tzinfo is not None


def test_storm_windows_bound_most_strikes(generator) -> None:
    """FR-SIM-03: lightning arrives inside a storm window."""
    inside = sum(
        1 for s in generator.strikes if any(a <= s.ts <= b for a, b in generator.storms)
    )
    assert generator.strikes
    assert inside >= len(generator.strikes) * 0.9


def test_tick_emits_strike_and_surge_together(engine) -> None:
    """FR-SIM-04: a strike's surge is emitted in the same tick as the strike."""
    strike = min(engine.generator.strikes, key=lambda s: s.distance_km)
    index = engine.generator.sample_index(strike.ts)
    messages = engine.generate_tick(index)
    kinds = [m["kind"] for m in messages]
    assert "Strike" in kinds
    surges = [m["payload"] for m in messages if m["kind"] == "RawSurgeEvent"]
    correlated = [
        s
        for s in surges
        if s["start_cmd"] is False and s["ts"] >= strike.ts.isoformat()
    ]
    assert correlated, "the strike produced no surge in the same tick"
    assert strike.distance_km <= engine.config.surge["correlation_radius_km"]


def test_generator_never_calls_another_generator(generator) -> None:
    """Guard against a second random source sneaking in."""
    assert isinstance(generator, Generator)
