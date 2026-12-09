"""FR-SIM-08, FR-SIM-09, TR-ARC-04, EIR-08: scenarios, ground truth, no leakage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel
from shared.schemas.messages_v1 import NodeHeartbeat, RawReading, RawSurgeEvent, Strike

from backend.sim import streamer as streamer_module
from backend.sim.scenarios import SCENARIO_DIR, list_scenarios, load_scenario

EXPECTED_SCENARIOS = {
    "hot_afternoon",
    "startup_during_storm",
    "sensor_flatline",
    "link_down",
    "storm_multi_surge",
    "storm_damage",
    "drift_after_storm",
    "wide_time_left",
    "low_confidence",
    "untrusted_during_anomaly",
    "mark_fixed",
    "llm_unavailable",
}


def test_all_acceptance_scenarios_exist_and_parse() -> None:
    """FR-SIM-08: one file per acceptance scenario."""
    assert set(list_scenarios()) == EXPECTED_SCENARIOS
    for name in sorted(EXPECTED_SCENARIOS):
        spec = load_scenario(name)
        assert spec.covers, f"{name} declares no requirement ids"
        assert spec.start_offset_hours >= 0


def test_scenario_files_do_not_ship_ground_truth_to_the_edge() -> None:
    """TR-ARC-04: the spec object itself never marks faults as edge-visible."""
    for name in sorted(EXPECTED_SCENARIOS):
        assert load_scenario(name).faults_visible_to_edge is False


def test_scenarios_reference_known_assets_and_fault_kinds() -> None:
    from backend.sim.faults import FAULT_KINDS

    for name in sorted(EXPECTED_SCENARIOS):
        spec = load_scenario(name)
        for fault in spec.faults:
            assert fault.kind in FAULT_KINDS, f"{name}: unknown fault {fault.kind}"
            assert fault.asset_id in {"CH-1", "PU-1", "PU-2", "SB-1"}


def test_starting_a_scenario_records_ground_truth(engine, ground_truth) -> None:
    """FR-SIM-09: true cause, fault start and failure date per affected asset."""
    engine.start_scenario("drift_after_storm")
    assert ground_truth.records
    for record in ground_truth.records:
        assert record["scenario_id"] == "drift_after_storm"
        assert record["asset_id"] in {"CH-1", "PU-1"}
        assert record["true_cause"] in {
            "LIGHTNING_DAMAGE",
            "NORMAL_WEAR_FOULING",
            "NORMAL_LOAD",
            "SENSOR_FAULT",
            "LINK_DOWN",
        }
        assert record["fault_start"] is not None
    assert engine.state()["scenario"]["active"] is True


def test_scenario_offsets_are_relative_to_the_clock(engine) -> None:
    engine.clock.fast_forward(1)
    started = engine.clock.now
    spec = engine.start_scenario("storm_multi_surge")
    assert engine.extra_surges
    for surge in engine.extra_surges:
        assert surge.ts >= started
    assert spec.name == "storm_multi_surge"


def test_link_scenario_turns_the_node_down(engine) -> None:
    engine.start_scenario("link_down")
    assert engine.state()["links"]["node-pu2"]["state"] == "DOWN"


def test_link_endpoint_validates_node(engine) -> None:
    with pytest.raises(KeyError):
        engine.set_link("node-nope", "DOWN")
    engine.set_link("node-ch1", "DEGRADED")
    assert engine.state()["links"]["node-ch1"]["state"] == "DEGRADED"


def test_no_message_carries_scenario_name_fault_kind_or_ground_truth(engine) -> None:
    """TR-ARC-04, TR-SEC-08, EIR-08: the edge cannot see why a signal changed."""
    forbidden = set()
    for name in EXPECTED_SCENARIOS:
        forbidden.add(name)
        spec = load_scenario(name)
        for fault in spec.faults:
            forbidden.add(fault.kind)
    forbidden |= {
        "ground_truth",
        "true_cause",
        "failure_date",
        "fault_start",
        "scenario",
        "scenario_id",
        "LIGHTNING_DAMAGE",
        "NORMAL_WEAR_FOULING",
        "SENSOR_FAULT",
        "chiller_fouling",
    }

    schemas: dict[str, type[BaseModel]] = {
        "RawReading": RawReading,
        "RawSurgeEvent": RawSurgeEvent,
        "Strike": Strike,
        "NodeHeartbeat": NodeHeartbeat,
    }

    for name in ("drift_after_storm", "link_down", "sensor_flatline", "storm_multi_surge"):
        engine.reset()
        engine.start_scenario(name)
        for index in range(0, engine.generator.n, 7):
            for message in engine.generate_tick(index):
                payload = message["payload"]
                model = schemas[message["kind"]]
                # Exactly the v1 schema: extra="forbid" proves no hidden fields.
                model.model_validate(payload)
                assert set(payload) == set(model.model_fields)
                blob = json.dumps(payload).lower()
                leaked = [token for token in forbidden if token.lower() in blob]
                assert not leaked, f"{message['kind']} leaks {leaked}"


def test_streamer_source_never_writes_ground_truth() -> None:
    """TR-ARC-05: the engine takes a recorder callback; it never touches the store."""
    text = Path(streamer_module.__file__).read_text(encoding="utf-8")
    assert "import record_ground_truth" not in text
    assert "from backend.sim.ground_truth import" not in text
    assert "ground" + "_truth.db" not in text  # split so this test file stays clean too


def test_scenario_dir_contains_only_files() -> None:
    """Only scenario definitions live here besides the package machinery."""
    allowed = {".yaml", ".yml", ".json", ".py"}
    for path in SCENARIO_DIR.iterdir():
        if path.name == "__pycache__":
            continue
        if path.is_file() and path.suffix in allowed:
            continue
        raise AssertionError(f"unexpected entry in scenarios/: {path.name}")


def test_lightning_surges_come_with_their_strike(engine) -> None:
    """AT-05: a scenario's lightning surge needs a nearby strike just before it,
    or the edge cannot correlate it and adds no dose. Motor starts get none."""
    engine.start_scenario("storm_multi_surge")
    strikes = [s for tick in engine._extra_strikes_by_tick.values() for s in tick]
    assert len(strikes) == len(engine.extra_surges)
    for surge in engine.extra_surges:
        match = [s for s in strikes if 0 < (surge.ts - s.ts).total_seconds() <= 5]
        assert match and match[0].distance_km <= 5

    engine.reset()
    engine.start_scenario("startup_during_storm")
    assert not any(engine._extra_strikes_by_tick.values())
