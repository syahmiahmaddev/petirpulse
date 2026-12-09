"""SensorDoctor rule tests (FR-SD-01..08, TR-QA-01).

Pure functions and the tracker only: no network, no database. Each rule must fire
on its own fault and stay quiet on clean data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shared.schemas.messages_v1 import RawReading

from backend.app.config import load_config
from backend.edge.sensor_doctor import (
    SensorDoctorTracker,
    consistency_check,
    flatline_check,
    range_check,
)

T0 = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)


def reading(**overrides: Any) -> RawReading:
    """A physically consistent three-phase reading (400 V, 0.9 PF)."""
    power = overrides.pop("power_kw", 250.0)
    voltage = overrides.pop("voltage_v", 400.0)
    current = round(power * 1000.0 / (3.0**0.5 * voltage * 0.9), 2)
    base = {
        "asset_id": "CH-1",
        "node_id": "node-ch1",
        "ts": T0,
        "source_ts": T0,
        "power_kw": power,
        "voltage_v": voltage,
        "current_a": current,
        "vibration_mm_s": 1.3,
        "temp_c": 30.5,
        "outdoor_temp_c": 27.5,
        "occupancy": 0.85,
    }
    base.update(overrides)
    return RawReading(**base)


@pytest.fixture(scope="module")
def cfg() -> Any:
    return load_config()


def feed_sequence(tracker: SensorDoctorTracker, readings: list[RawReading]) -> list[Any]:
    return [tracker.feed(item) for item in readings]


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


# -- FR-SD-01 flat line ------------------------------------------------------


def test_flat_line_flags_after_n_unchanged_samples(cfg: Any) -> None:
    n = cfg.sensor_doctor.flatline_samples
    tracker = SensorDoctorTracker(cfg=cfg)
    readings = [reading(temp_c=30.5, ts=at(60 * i), source_ts=at(60 * i)) for i in range(n + 1)]
    checks = feed_sequence(tracker, readings)
    # The n-th unchanged sample is the first flagged one; before it the sensor is fine.
    assert checks[n - 1].trust["temp_c"] == "TRUSTED"
    assert checks[n].trust["temp_c"] == "UNTRUSTED"
    assert any("flat" in reason for reason in checks[n].reasons["temp_c"])


def test_normal_variation_is_not_a_flat_line(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    readings = [
        reading(temp_c=30.0 + 0.5 * (i % 3), ts=at(60 * i), source_ts=at(60 * i)) for i in range(20)
    ]
    for check in feed_sequence(tracker, readings):
        assert check.trust["temp_c"] == "TRUSTED"


def test_flatline_check_counts_only_changes_below_tolerance(cfg: Any) -> None:
    assert flatline_check(10.0, 10.0, 3, cfg) == 4
    assert flatline_check(10.0, 12.0, 3, cfg) == 0
    assert flatline_check(None, 10.0, 3, cfg) == 0


# -- FR-SD-02 missing data ---------------------------------------------------


def test_missing_value_is_suspect_then_untrusted_when_repeated(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    first = tracker.feed(reading(vibration_mm_s=None))
    assert first.trust["vibration_mm_s"] == "SUSPECT"
    second = tracker.feed(reading(vibration_mm_s=None, ts=at(60), source_ts=at(60)))
    assert second.trust["vibration_mm_s"] == "UNTRUSTED"


def test_recovered_sensor_is_trusted_again(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    tracker.feed(reading(vibration_mm_s=None))
    tracker.feed(reading(vibration_mm_s=None, ts=at(60), source_ts=at(60)))
    recovered = tracker.feed(reading(ts=at(120), source_ts=at(120)))
    assert recovered.trust["vibration_mm_s"] == "TRUSTED"
    # The recovery is itself a status change the core needs, to close the ticket.
    assert [s.trust for s in recovered.statuses if s.sensor_id.endswith("vibration_mm_s")] == [
        "TRUSTED"
    ]


# -- FR-SD-03 out of range ---------------------------------------------------


def test_out_of_range_value_is_untrusted(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    check = tracker.feed(reading(voltage_v=900.0, power_kw=250.0))
    assert check.trust["voltage_v"] == "UNTRUSTED"
    assert any("outside range" in r for r in check.reasons["voltage_v"])


def test_range_check_uses_configured_ranges(cfg: Any) -> None:
    assert range_check("temp_c", 75.0, cfg) is not None
    assert range_check("temp_c", 20.0, cfg) is None
    assert range_check("unknown_channel", 1e9, cfg) is None


# -- FR-SD-04 physical consistency ------------------------------------------


def test_power_mismatch_is_flagged(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    # Current 40% too low for the power and voltage reported.
    check = tracker.feed(reading(current_a=200.0))
    assert check.trust["power_kw"] == "SUSPECT"
    assert any("differs from V x I x PF" in r for r in check.reasons["power_kw"])


def test_consistent_reading_passes_the_consistency_check(cfg: Any) -> None:
    item = reading()
    assert consistency_check(item.power_kw, item.voltage_v, item.current_a, cfg) is None
    assert consistency_check(None, item.voltage_v, item.current_a, cfg) is None


# -- FR-SD-05 trust with reasons, emitted on change only ---------------------


def test_clean_data_is_trusted_with_no_status_messages(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    # Every channel varies: constant values would be a genuine flat line.
    readings = [
        reading(
            power_kw=240.0 + 0.4 * (i % 7),
            voltage_v=399.5 + 0.2 * (i % 6),
            temp_c=30.0 + 0.2 * (i % 5),
            vibration_mm_s=1.2 + 0.05 * (i % 4),
            ts=at(60 * i),
            source_ts=at(60 * i),
        )
        for i in range(12)
    ]
    for check in feed_sequence(tracker, readings):
        assert check.overall == "TRUSTED"
        assert check.statuses == []


def test_status_is_sent_once_per_change_not_per_sample(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    readings = [reading(temp_c=30.5, ts=at(60 * i), source_ts=at(60 * i)) for i in range(12)]
    checks = feed_sequence(tracker, readings)
    flat_statuses = [s for c in checks for s in c.statuses if s.sensor_id == "CH-1:temp_c"]
    assert len(flat_statuses) == 1
    assert flat_statuses[0].trust == "UNTRUSTED"
    assert flat_statuses[0].node_id == "node-ch1"


# -- FR-SD-08 node silent versus single bad sensor ---------------------------


def test_all_assets_on_a_node_silent_is_a_silent_node(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    for asset in ("PU-1", "PU-2"):
        tracker.feed(reading(asset_id=asset, node_id="node-pu", ts=at(0), source_ts=at(0)))
    limit = cfg.sensor_doctor.gap_multiplier * 60
    # Just inside the gap limit: nothing is silent.
    assert tracker.silent_nodes(at(limit - 1), 60) == {}
    # Every asset on the node is past the limit: the node is silent.
    assert tracker.silent_nodes(at(limit + 1), 60) == {"node-pu": ["PU-1", "PU-2"]}


def test_one_live_asset_keeps_the_node_from_being_silent(cfg: Any) -> None:
    tracker = SensorDoctorTracker(cfg=cfg)
    tracker.feed(reading(asset_id="PU-1", node_id="node-pu", ts=at(0), source_ts=at(0)))
    tracker.feed(reading(asset_id="PU-2", node_id="node-pu", ts=at(600), source_ts=at(600)))
    # PU-1 is long overdue but PU-2 reported: this is a sensor gap, not a dead link.
    assert tracker.silent_nodes(at(601), 60) == {}


def test_switchboard_without_a_vibration_meter_stays_trusted() -> None:
    """SB-1 has no rotating load: no vibration value is not a sensor fault."""
    from datetime import timedelta

    from backend.app.config import load_config
    from backend.edge.sensor_doctor import SensorDoctorTracker

    tracker = SensorDoctorTracker(cfg=load_config())
    for hour in range(6):
        ts = T0 + timedelta(hours=hour)
        check = tracker.feed(
            reading(
                asset_id="SB-1",
                node_id="node-sb1",
                ts=ts,
                source_ts=ts,
                power_kw=120.0 + hour,
                vibration_mm_s=None,
                temp_c=31.0 + hour * 0.1,
            )
        )
    assert "vibration_mm_s" not in check.trust
    assert all(value == "TRUSTED" for value in check.trust.values())
