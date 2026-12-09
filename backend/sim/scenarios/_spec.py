"""Scenario files for the acceptance demos (FR-SIM-08, AT-01 to AT-11).

A scenario file may name faults freely: it is read inside this process only.
Scenario names, file names and fault kinds are never copied into a message sent
to the edge or to the core API (TR-ARC-04, TR-SEC-08, EIR-08).

Timing semantics
----------------
``start_offset_hours`` is measured from the simulated clock when the scenario is
started by the operator, so "+14 days after the storm" works whatever the clock
says. Ground truth is written when the scenario starts (FR-SIM-09).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

SCENARIO_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class FaultSpec:
    """One fault to inject, in scenario-file form."""

    kind: str
    asset_id: str
    start_offset_hours: float = 0.0
    duration_hours: float = 72.0
    signal: str = "power_kw"
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SurgeSpec:
    """An extra surge the scenario fires, so the edge sees it at a known time."""

    asset_id: str
    start_offset_hours: float = 0.0
    peak_v: float = 2600.0
    rise_us: float = 8.0
    duration_us: float = 80.0
    energy_j: float = 300.0
    start_cmd: bool = False
    # A lightning surge needs the strike that caused it, or the edge has nothing
    # to correlate it with and calls it UNKNOWN (no dose). ``None`` means "use
    # the simulator default"; a motor start (start_cmd) never gets a strike.
    strike: bool = True
    strike_distance_km: float | None = None


@dataclass(frozen=True)
class GroundTruthSpec:
    asset_id: str
    true_cause: str
    failure_date: datetime | None = None
    notes: str = ""


@dataclass(frozen=True)
class ScenarioSpec:
    """A parsed scenario file."""

    name: str
    title: str
    covers: tuple[str, ...]
    start_offset_hours: float
    faults: tuple[FaultSpec, ...]
    surges: tuple[SurgeSpec, ...]
    ground_truth: tuple[GroundTruthSpec, ...]
    hot_afternoon: tuple[float, float, float] | None = None  # start_h, end_h, delta_c
    link: dict[str, str] = field(default_factory=dict)  # node_id -> UP/DEGRADED/DOWN
    clock: dict[str, Any] = field(default_factory=dict)  # e.g. {"speed": 0.5}
    faults_visible_to_edge: bool = False  # always false; documented for reviewers


def _as_float(value: Any, default: float) -> float:
    return float(default if value is None else value)


def parse_scenario(data: dict[str, Any], name: str) -> ScenarioSpec:
    faults = tuple(
        FaultSpec(
            kind=str(item["kind"]),
            asset_id=str(item["asset"]),
            start_offset_hours=_as_float(item.get("start_offset_hours"), 0.0),
            duration_hours=_as_float(item.get("duration_hours"), 72.0),
            signal=str(item.get("signal", "power_kw")),
            params=dict(item.get("params") or {}),
        )
        for item in (data.get("faults") or [])
    )
    surges = tuple(
        SurgeSpec(
            asset_id=str(item["asset"]),
            start_offset_hours=_as_float(item.get("start_offset_hours"), 0.0),
            peak_v=_as_float(item.get("peak_v"), 2600.0),
            rise_us=_as_float(item.get("rise_us"), 8.0),
            duration_us=_as_float(item.get("duration_us"), 80.0),
            energy_j=_as_float(item.get("energy_j"), 300.0),
            start_cmd=bool(item.get("start_cmd", False)),
            strike=bool(item.get("strike", not bool(item.get("start_cmd", False)))),
            strike_distance_km=(
                None
                if item.get("strike_distance_km") is None
                else _as_float(item.get("strike_distance_km"), 0.0)
            ),
        )
        for item in (data.get("surges") or [])
    )
    truth = tuple(
        GroundTruthSpec(
            asset_id=str(item["asset"]),
            true_cause=str(item["true_cause"]),
            failure_date=_parse_ts(item.get("failure_date")),
            notes=str(item.get("notes", "")),
        )
        for item in (data.get("ground_truth") or [])
    )
    hot = data.get("hot_afternoon")
    return ScenarioSpec(
        name=name,
        title=str(data.get("title", name)),
        covers=tuple(str(c) for c in (data.get("covers") or [])),
        start_offset_hours=_as_float(data.get("start_offset_hours"), 24.0),
        faults=faults,
        surges=surges,
        ground_truth=truth,
        hot_afternoon=(
            (
                _as_float(hot.get("start_hours"), 0.0),
                _as_float(hot.get("end_hours"), 0.0),
                _as_float(hot.get("delta_c"), 0.0),
            )
            if isinstance(hot, dict)
            else None
        ),
        link={str(k): str(v) for k, v in (data.get("link") or {}).items()},
        clock=dict(data.get("clock") or {}),
        faults_visible_to_edge=False,
    )


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    from datetime import UTC

    return datetime.fromisoformat(str(value)).replace(tzinfo=UTC)


def load_scenario(name: str, scenario_dir: Path | None = None) -> ScenarioSpec:
    """Load one scenario by name from ``backend/sim/scenarios/``."""
    directory = scenario_dir or SCENARIO_DIR
    for suffix in (".yaml", ".yml", ".json"):
        path = directory / f"{name}{suffix}"
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle) if suffix == ".json" else (yaml.safe_load(handle) or {})
        return parse_scenario(data, name)
    raise FileNotFoundError(f"unknown scenario {name!r}")


def list_scenarios(scenario_dir: Path | None = None) -> list[str]:
    directory = scenario_dir or SCENARIO_DIR
    return sorted(p.stem for p in directory.glob("*.y*ml"))


def scenario_anchor(spec: ScenarioSpec, started_at: datetime) -> datetime:
    return started_at + timedelta(hours=spec.start_offset_hours)


__all__ = [
    "SCENARIO_DIR",
    "FaultSpec",
    "GroundTruthSpec",
    "ScenarioSpec",
    "SurgeSpec",
    "list_scenarios",
    "load_scenario",
    "parse_scenario",
    "scenario_anchor",
]
