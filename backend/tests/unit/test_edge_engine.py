"""Edge pipeline tests (EIR-05, FR-SD-06, FR-SG-02, FR-SG-04, FR-SD-08, FR-NET-02).

Simulator messages go in, edge messages come out, with no sockets involved.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shared.schemas.messages_v1 import frame

from backend.app.config import load_config
from backend.edge.engine import EdgeEngine

T0 = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest.fixture()
def cfg() -> Any:
    return load_config()


def reading(hour: int, **overrides: Any) -> dict[str, Any]:
    power = overrides.pop("power_kw", 250.0)
    payload = {
        "asset_id": "CH-1",
        "node_id": "node-ch1",
        "ts": (T0 + hour * HOUR).isoformat(),
        "source_ts": (T0 + hour * HOUR).isoformat(),
        "power_kw": power,
        "voltage_v": 400.0 + 0.3 * (hour % 5),
        "current_a": None if power is None else round(power * 1000.0 / (3.0**0.5 * 400.0 * 0.9), 2),
        "vibration_mm_s": 1.3 + 0.02 * (hour % 6),
        "temp_c": 30.5 + 0.1 * (hour % 7),
        "outdoor_temp_c": 27.5,
        "occupancy": 0.85,
        "startup_flag": False,
    }
    payload.update(overrides)
    return frame("RawReading", payload)


def strike(hours: float, distance_km: float = 2.0) -> dict[str, Any]:
    ts = (T0 + hours * HOUR).isoformat()
    return frame(
        "Strike",
        {
            "strike_id": f"STR-{hours}",
            "ts": ts,
            "lat": 3.139,
            "lon": 101.687,
            "strength_ka": 40.0,
            "distance_km": distance_km,
        },
    )


def surge(hours: float, **overrides: Any) -> dict[str, Any]:
    payload = {
        "event_id": "SRG-1",
        "asset_id": "CH-1",
        "ts": (T0 + hours * HOUR + timedelta(seconds=1)).isoformat(),
        "peak_v": 3000.0,
        "rise_us": 5.0,
        "duration_us": 80.0,
        "energy_j": 400.0,
        "start_cmd": False,
    }
    payload.update(overrides)
    return frame("RawSurgeEvent", payload)


def heartbeat(hour: int, node: str = "node-ch1", state: str = "UP") -> dict[str, Any]:
    return frame(
        "NodeHeartbeat",
        {
            "node_id": node,
            "ts": (T0 + hour * HOUR).isoformat(),
            "signal_dbm": -85.0,
            "latency_ms": 30.0,
            "loss_pct": 0.5,
            "state": state,
            "simulated": True,
        },
    )


def types_of(messages: list[tuple[str, dict[str, Any]]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for message_type, _ in messages:
        counts[message_type] = counts.get(message_type, 0) + 1
    return counts


def test_reading_produces_a_summary_with_per_channel_trust(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    out = engine.handle(reading(0))
    summary = next(payload for kind, payload in out if kind == "reading_summary")
    assert summary["asset_id"] == "CH-1"
    assert summary["power"] == 250.0
    assert summary["trust"]["power_kw"] == "TRUSTED"
    assert summary["residual"] is None  # the baseline is not trained yet
    # One byte counter per sample instant, not one per message.
    assert types_of(out)["byte_counter"] == 1
    assert (
        types_of(engine.handle(reading(0, asset_id="PU-1", node_id="node-pu1"))).get(
            "byte_counter", 0
        )
        == 0
    )


def test_untrusted_power_never_gets_a_residual(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    engine.handle(reading(0))
    # Force the power channel to UNTRUSTED by feeding a flat line long enough.
    n = cfg.sensor_doctor.flatline_samples
    statuses: list[dict[str, Any]] = []
    for hour in range(1, n + 2):
        for kind, payload in engine.handle(
            reading(hour, power_kw=250.0, voltage_v=400.0 + 0.3 * (hour % 5))
        ):
            if kind == "sensor_status":
                statuses.append(payload)
    assert any(s["sensor_id"] == "CH-1:power_kw" and s["trust"] == "UNTRUSTED" for s in statuses)
    out = engine.handle(reading(n + 2, power_kw=250.0))
    summary = next(payload for kind, payload in out if kind == "reading_summary")
    assert summary["trust"]["power_kw"] == "UNTRUSTED"
    assert summary["residual"] is None  # FR-SD-06


def test_missing_power_sends_a_sensor_status_but_no_summary(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    out = engine.handle(reading(0, power_kw=None))
    assert "reading_summary" not in types_of(out)
    statuses = [payload for kind, payload in out if kind == "sensor_status"]
    assert {s["sensor_id"] for s in statuses} >= {"CH-1:power_kw", "CH-1:current_a"}
    assert all(s["trust"] in {"SUSPECT", "UNTRUSTED"} for s in statuses)


def test_startup_surge_adds_no_dose(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    engine.handle(strike(0))
    out = engine.handle(surge(0, peak_v=600.0, rise_us=30.0, duration_us=150_000.0, start_cmd=True))
    record = next(payload for kind, payload in out if kind == "surge_event")
    assert record["class"] == "MOTOR_STARTUP"
    assert record["dose_increment"] == 0.0  # FR-SG-02
    assert "dose_update" not in types_of(out)
    assert engine.ledger.asset_dose("CH-1") == 0.0


def test_lightning_surge_adds_dose_to_the_asset_and_its_spd(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    engine.handle(strike(0))
    out = engine.handle(surge(0))
    record = next(payload for kind, payload in out if kind == "surge_event")
    assert record["class"] == "LIGHTNING_SURGE"
    assert record["dose_increment"] > 0.0
    updates = {payload["asset_id"]: payload for kind, payload in out if kind == "dose_update"}
    assert set(updates) == {"CH-1", "SPD-1"}  # FR-SG-03: asset and protecting SPD
    assert updates["CH-1"]["dose"] == pytest.approx(
        record["dose_increment"] * cfg.assets["CH-1"].exposure_weight
    )
    assert updates["SPD-1"]["dose"] == pytest.approx(record["dose_increment"])
    assert updates["SPD-1"]["spd_consumed_pct"] is not None
    assert engine.ledger.asset_dose("CH-1") == pytest.approx(updates["CH-1"]["dose"])


def test_unknown_surge_is_recorded_without_dose(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    out = engine.handle(surge(0))  # no strike anywhere near
    record = next(payload for kind, payload in out if kind == "surge_event")
    assert record["class"] == "UNKNOWN"
    assert record["dose_increment"] == 0.0
    assert "dose_update" not in types_of(out)


def test_surge_on_an_untrusted_asset_adds_no_dose(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    n = cfg.sensor_doctor.flatline_samples
    for hour in range(n + 2):
        engine.handle(reading(hour, power_kw=250.0))
    assert engine.doctor.channel_trust("CH-1", "power_kw") == "UNTRUSTED"
    engine.handle(strike(n + 2))
    out = engine.handle(surge(n + 2))
    record = next(payload for kind, payload in out if kind == "surge_event")
    assert record["class"] == "LIGHTNING_SURGE"
    assert record["dose_increment"] == 0.0  # FR-SD-06
    assert engine.ledger.asset_dose("CH-1") == 0.0


def test_seeded_dose_resumes_from_the_core_totals(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    engine.seed_dose({"CH-1": 40.0, "PU-1": 5.0}, {"SPD-1": 50.0})
    assert engine.ledger.asset_dose("CH-1") == 40.0
    assert engine.ledger.spd_dose("SPD-1") == 50.0
    engine.handle(strike(0))
    out = engine.handle(surge(0))
    asset = next(p for k, p in out if k == "dose_update" and p["asset_id"] == "CH-1")
    assert asset["dose"] > 40.0  # the new increment is added, not a restart from zero


def test_silent_node_is_reported_as_link_down_not_a_sensor_fault(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    engine.handle(reading(0))
    engine.handle(heartbeat(0))
    limit_hours = cfg.sensor_doctor.gap_multiplier
    out = engine.handle(heartbeat(limit_hours + 1))
    link_messages = [p for k, p in out if k == "link_status"]
    down = [m for m in link_messages if m["node_id"] == "node-ch1" and m["state"] == "DOWN"]
    assert len(down) == 1
    assert "sensor_status" not in types_of(out)  # FR-SD-08


def test_heartbeat_state_is_forwarded(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    out = engine.handle(heartbeat(0, state="DEGRADED"))
    link = next(p for k, p in out if k == "link_status")
    assert link["state"] == "DEGRADED"
    assert link["simulated"] is True


def test_drift_candidate_flows_to_the_core_as_anomaly_candidate(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    candidates: list[dict[str, Any]] = []
    days = cfg.chillersense.training_days
    # The fault starts on day 15; three qualifying days close when day 18 begins.
    for hour in range((days + 5) * 24):
        excess = 60.0 if hour >= days * 24 + 24 else 0.0
        # A daily cycle the baseline can learn, so the residual is only the fault.
        load = 250.0 + 20.0 * math.cos(2 * math.pi * (hour % 24) / 24)
        for kind, payload in engine.handle(reading(hour, power_kw=load + excess)):
            if kind == "anomaly_candidate":
                candidates.append(payload)
    assert [c["kind"] for c in candidates] == ["DRIFT"]
    assert candidates[0]["excess_kw"] == pytest.approx(60.0, abs=5.0)
    assert candidates[0]["excess_kw"] > 0
    assert candidates[0]["schema_version"] == "1"


def test_messages_carry_only_schema_fields(cfg: Any) -> None:
    engine = EdgeEngine(cfg)
    out = engine.handle(reading(0))
    summary = next(payload for kind, payload in out if kind == "reading_summary")
    assert set(summary) == {
        "schema_version",
        "asset_id",
        "ts",
        "source_ts",
        "power",
        "expected",
        "residual",
        "startup_flag",
        "trust",
    }


def test_engine_handles_real_simulator_ticks(cfg: Any) -> None:
    """A few real simulator ticks through the pipeline, end to end, no sockets."""
    from backend.sim.generator import SimConfig
    from backend.sim.streamer import SimEngine

    sim_config = SimConfig(**{**SimConfig.from_app_config(cfg).__dict__, "days": 2})
    sim = SimEngine(sim_config, app_config=cfg, start_ts=T0, ground_truth_recorder=lambda **_: None)
    engine = EdgeEngine(cfg)
    seen: dict[str, int] = {}
    for index in range(48):
        for tick_message in sim.generate_tick(index):
            stream_frame = frame(tick_message["kind"], tick_message["payload"])
            for message_type, payload in engine.handle(stream_frame):
                seen[message_type] = seen.get(message_type, 0) + 1
                engine.counters.count(message_type, payload)
    assert seen.get("reading_summary", 0) == 48 * 4  # four assets, hourly
    assert seen.get("link_status", 0) == 48 * 4  # one heartbeat per node per sample
    assert seen.get("byte_counter", 0) == 48
    assert engine.counters.reduction_pct() is None  # raw bytes come from the simulator
    # The simulator counts raw bytes on its streaming path; stand in for that here.
    engine.counters.raw_bytes = 1_000_000
    assert engine.counters.reduction_pct() > 0


def test_engine_reads_the_wire_frame_and_refuses_what_it_does_not_understand(cfg: Any) -> None:
    """Regression: the stream carries ``{"v", "type", "data"}``, nothing else.

    An earlier engine read an internal ``kind``/``payload`` shape and silently
    ignored every real frame, so the live edge stored nothing at all.
    """
    engine = EdgeEngine(cfg)
    out = engine.handle(frame("RawReading", reading(0)["data"]))
    assert [message_type for message_type, _ in out] == ["byte_counter", "reading_summary"]
    assert engine.handle(frame("SomeNewGatewayMessage", {"x": 1})) == []  # ignored, EIR-08
    with pytest.raises(ValueError, match="version"):
        engine.handle({"v": 2, "type": "RawReading", "data": reading(0)["data"]})
    with pytest.raises(ValueError):
        engine.handle({"kind": "RawReading", "payload": reading(0)["data"]})


def test_storm_closes_after_the_quiet_window_and_emits_a_summary(cfg: Any) -> None:
    """FR-SG-07 / FR-SG-09: the summary lists the dose each asset absorbed."""
    quiet = cfg.surge.storm_end_quiet_minutes
    engine = EdgeEngine(cfg)
    engine.handle(strike(0))
    engine.handle(surge(0.0))  # one second after the strike: lightning, dose to CH-1
    assert engine.storm.is_active
    engine.handle(reading(quiet / 60.0 - 0.1))  # still inside the quiet window
    assert engine.storm_summaries == []
    engine.handle(reading(quiet / 60.0 + 1.0))
    assert not engine.storm.is_active
    assert len(engine.storm_summaries) == 1
    summary = engine.storm_summaries[0]
    assert summary["strike_count"] == 1 and summary["surge_count"] == 1
    assert list(summary["dose_by_asset"]) == ["CH-1"] and summary["dose_by_asset"]["CH-1"] > 0
    assert "modelling assumption" in summary["dose_model"]


def test_strikes_are_forwarded_to_the_core(cfg: Any) -> None:
    """FR-SG-09 / FR-STM-03: post-storm triage and the strike map read the core's store."""
    engine = EdgeEngine(cfg)
    out = engine.handle(strike(0))
    assert types_of(out).get("strike") == 1
