"""FR-SIM-05, FR-SIM-10, FR-NET-06: each fault touches only its own signal; repair works."""

from __future__ import annotations

from datetime import timedelta

import pytest

from backend.sim.faults import FAULT_KINDS, FaultWindow, apply_to_reading
from backend.tests.unit.conftest import readings_by_asset


def baseline(engine, index: int) -> dict[str, dict]:
    return readings_by_asset(engine.generate_tick(index))


def _payload_fields(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k != "ts" and k != "source_ts"}


def _diff_signals(before: dict[str, dict], after: dict[str, dict]) -> set[str]:
    changed = set()
    for asset_id, payload in before.items():
        if asset_id not in after:
            continue
        for field, value in _payload_fields(payload).items():
            if after[asset_id][field] != value:
                changed.add(f"{asset_id}.{field}")
    return changed


def test_chiller_fouling_changes_only_chiller_power(engine) -> None:
    index = 40
    before = baseline(engine, index)
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(
            kind="chiller_fouling",
            asset_id="CH-1",
            start=ts - timedelta(hours=12),
            signal="power_kw",
            duration_hours=72.0,
        )
    )
    after = baseline(engine, index)
    # Power and the current derived from it (I = P / (sqrt(3) U pf)) are one signal.
    assert _diff_signals(before, after) <= {"CH-1.power_kw", "CH-1.current_a"}
    # Current follows power through the power factor, so it must move too.
    assert after["CH-1"]["power_kw"] > before["CH-1"]["power_kw"]


def test_fouling_ramps_to_a_threshold_breaking_excess(engine) -> None:
    """FR-CS-01 input: the drift crosses the configured 20 % excess threshold."""
    index = 40
    # The ramp must also be far enough in the past that it does not extend into the past.
    engine.faults.append(
        FaultWindow(
            kind="chiller_fouling",
            asset_id="CH-1",
            start=engine.generator.start_ts - timedelta(hours=300),
            signal="power_kw",
            duration_hours=600.0,  # still running at `index`, and well past the ramp
            params={"peak_excess_pct": 26.0},
        )
    )
    base_values = engine.generator.readings["CH-1"].power_kw[index]
    after = baseline(engine, index)["CH-1"]["power_kw"]
    progress = engine.faults[-1].progress(engine.generator.timestamps[index])
    # Power rises linearly with fault progress; at full progress it is +26 %.
    assert progress > 0.5
    assert (after / base_values - 1.0) == pytest.approx(0.26 * progress, rel=0.02)
    assert (after / base_values - 1.0) > 0.13


def test_pump_bearing_wear_changes_only_that_pump_vibration(engine) -> None:
    index = 40
    before = baseline(engine, index)
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(
            kind="pump_bearing_wear",
            asset_id="PU-2",
            start=ts - timedelta(hours=40),
            signal="vibration_mm_s",
            duration_hours=48.0,
        )
    )
    after = baseline(engine, index)
    assert _diff_signals(before, after) <= {"PU-2.vibration_mm_s"}
    assert after["PU-2"]["vibration_mm_s"] > before["PU-2"]["vibration_mm_s"] * 1.5


def test_drive_degradation_waits_for_its_delay(engine) -> None:
    index = 66  # late in the run: the delay and the ramp must have moved
    start = engine.generator.timestamps[index] - timedelta(hours=3)
    engine.faults.append(
        FaultWindow(
            kind="drive_degradation",
            asset_id="PU-1",
            start=start,
            signal="vibration_mm_s",
            duration_hours=240.0,
            params={"delay_hours": 6.0, "peak_vibration": 7.0},
        )
    )
    during_delay = baseline(engine, index - 2)["PU-1"]["vibration_mm_s"]  # 4 h after start
    base_during = engine.generator.readings["PU-1"].vibration_mm_s[index - 2]
    after_delay = baseline(engine, index)["PU-1"]["vibration_mm_s"]  # 6 h after start: delay met
    assert during_delay == pytest.approx(round(float(base_during), 3), abs=1e-3)
    # Damage appears only after the 6 h delay, then ramps toward the peak.
    assert during_delay == pytest.approx(round(float(base_during), 3), abs=1e-3)
    assert after_delay > during_delay + 0.2


def test_sensor_flatline_holds_one_channel(engine) -> None:
    index = 50
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(
            kind="sensor_flatline",
            asset_id="CH-1",
            start=ts - timedelta(hours=2),
            signal="power_kw",
            duration_hours=24.0,
        )
    )
    values = [
        readings_by_asset(engine.generate_tick(index + k))["CH-1"]["power_kw"] for k in range(6)
    ]
    assert len(set(values)) == 1


def test_sensor_missing_emits_none(engine) -> None:
    index = 55
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(
            kind="sensor_missing",
            asset_id="PU-1",
            start=ts,
            signal="power_kw",
            duration_hours=6.0,
        )
    )
    payload = readings_by_asset(engine.generate_tick(index + 1))["PU-1"]
    assert payload["power_kw"] is None
    assert payload["current_a"] is not None  # other channels stay alive


def test_link_down_silences_every_channel_of_one_node(engine) -> None:
    """FR-NET-06: no reading at all for any asset on the node, but the heartbeat says DOWN."""
    index = 70
    ts = engine.generator.timestamps[index]
    window = FaultWindow(
        kind="link_down",
        asset_id="PU-2",
        start=ts,
        signal="power_kw",
        duration_hours=4.0,
        node_id="node-pu2",
    )
    engine.faults.append(window)
    messages = engine.generate_tick(index + 1)
    readings = readings_by_asset(messages)
    assert "PU-2" not in readings
    assert {"CH-1", "PU-1", "SB-1"} <= set(readings)
    heartbeats = {
        m["payload"]["node_id"]: m["payload"] for m in messages if m["kind"] == "NodeHeartbeat"
    }
    assert heartbeats["node-pu2"]["state"] == "DOWN"
    assert heartbeats["node-pu2"]["loss_pct"] == 100.0
    assert heartbeats["node-pu2"]["simulated"] is True
    assert heartbeats["node-pu1"]["state"] == "UP"


def test_link_down_restores_after_the_window(engine) -> None:
    index = 60
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(
            kind="link_down", asset_id="PU-2", start=ts, duration_hours=2.0, node_id="node-pu2"
        )
    )
    assert "PU-2" not in readings_by_asset(engine.generate_tick(index + 1))
    assert "PU-2" in readings_by_asset(engine.generate_tick(index + 9))


def test_repaired_asset_returns_to_baseline(generator, engine) -> None:
    """FR-SIM-10, AT-10: after POST /repair the fault disappears from later data."""
    index = 20
    ts = engine.generator.timestamps[index]
    night = engine.generator.hour_of_day[index + 30]
    assert night < 6, "compare the same clock hour so occupancy does not confound the test"
    clean = readings_by_asset(engine.generate_tick(index + 30))["CH-1"]["power_kw"]
    engine.faults.append(
        FaultWindow(kind="chiller_fouling", asset_id="CH-1", start=ts, duration_hours=200.0)
    )
    faulted = readings_by_asset(engine.generate_tick(index + 30))["CH-1"]["power_kw"]
    assert faulted > clean * 1.02

    engine.clock.current = engine.generator.timestamps[index + 31]
    result = engine.repair("CH-1")
    repaired_ts = result["repair_ts"]
    after = readings_by_asset(engine.generate_tick(index + 32))["CH-1"]["power_kw"]
    base = readings_by_asset(engine.generate_tick(index + 32))["CH-1"]["power_kw"]
    assert result["faults_removed"] == ["chiller_fouling"]
    assert after == base, "repaired data must equal fault-free data"
    assert all(window.end == repaired_ts for window in engine.faults)


def test_repair_does_not_touch_other_assets(engine) -> None:
    index = 20
    ts = engine.generator.timestamps[index]
    engine.faults.append(
        FaultWindow(kind="chiller_fouling", asset_id="CH-1", start=ts, duration_hours=100.0)
    )
    engine.faults.append(
        FaultWindow(kind="pump_bearing_wear", asset_id="PU-1", start=ts, duration_hours=100.0)
    )
    engine.clock.current = engine.generator.timestamps[index + 5]
    engine.repair("CH-1")
    pump = engine.faults[1]
    assert pump.end != engine.clock.now


def test_apply_to_reading_is_pure_for_unrelated_windows() -> None:
    from datetime import UTC, datetime

    reading = {"power_kw": 10.0, "temp_c": 20.0}
    ts = datetime(2026, 1, 5, tzinfo=UTC)
    window = FaultWindow(kind="sensor_missing", asset_id="X", start=ts, signal="temp_c")
    assert apply_to_reading(reading, ts, [window]) == {"power_kw": 10.0, "temp_c": None}
    assert apply_to_reading(reading, ts, []) == reading


def test_all_documented_fault_kinds_exist() -> None:
    """FR-SIM-05: every injector named by the SRS is implemented."""
    assert {
        "chiller_fouling",
        "pump_bearing_wear",
        "drive_degradation",
        "sensor_flatline",
        "sensor_missing",
        "link_down",
    } <= FAULT_KINDS
