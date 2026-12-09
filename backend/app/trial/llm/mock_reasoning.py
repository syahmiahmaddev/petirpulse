"""Evidence-reading answers for the offline mock provider.

The plain mock returns one canned answer for every case, which tests rely on.
For an offline demo that hides what the trial does: every asset would get the
same "normal load" verdict whatever its evidence. This module reads the
evidence packet from the prompt and builds each agent's answer from it, with
simple, fixed rules, so CH-1, PU-1, PU-2, SB-1 or any other asset each get
answers about their own data.

It is still a mock. Nothing here is a model: the rules are plain heuristics,
the trial is stored with ``mock=true`` and the UI labels it "Mock". It must
never be used to build ``cached/verdicts.json``. Every number quoted comes from
the packet, and every cited id is checked to exist in it.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Mock-only heuristics (not product thresholds, which live in config.yaml).
# A residual mean this many residual standard deviations above zero counts as
# "clearly above the baseline" for the mock's argument.
_RESIDUAL_SIGNAL_SIGMAS = 0.5
_BASE_CONFIDENCE = 0.5
_CONFIDENCE_PER_SUPPORT = 0.1
_CONFIDENCE_CEILING = 0.85
_CONFIDENCE_THIN_EVIDENCE = 0.4
_HIGH_CRITICALITY = 0.8
_SHORT_TIME_LEFT_DAYS = 14

_PACKET_RE = re.compile(r"<evidence_packet>\s*(\{.*\})\s*</evidence_packet>", re.DOTALL)

_ACTIONS: dict[str, dict[str, list[str]]] = {
    "LIGHTNING_DAMAGE": {
        "default": [
            "Inspect the surge protection device and replace it if it is spent.",
            "Check terminals, drive electronics and insulation for surge damage.",
        ],
        "switchboard": [
            "Inspect the SPD cartridges and status indicators; replace spent ones.",
            "Thermal-scan the busbars and breakers for heat from surge damage.",
        ],
    },
    "NORMAL_WEAR_FOULING": {
        "chiller": [
            "Inspect and clean the condenser and evaporator tubes.",
            "Check refrigerant charge and approach temperatures.",
        ],
        "pump": [
            "Check bearing condition, lubrication and shaft alignment.",
            "Measure vibration at the bearings and compare with the last inspection.",
        ],
        "default": [
            "Schedule an on-site inspection of the asset's wearing parts.",
        ],
    },
    "SENSOR_FAULT": {
        "default": [
            "Check the sensor wiring and calibration before acting on the machine.",
        ],
    },
    "NORMAL_LOAD": {
        "default": ["Continue monitoring; no maintenance action is needed now."],
    },
    "LINK_DOWN": {
        "default": ["Restore the network link, then re-check the asset's data."],
    },
}


def packet_from_prompt(user: str) -> dict[str, Any] | None:
    """The evidence packet the prompt carries, or ``None`` when there is none."""
    match = _PACKET_RE.search(user)
    if match is None:
        return None
    try:
        packet = json.loads(match.group(1))
    except ValueError:
        return None
    return packet if isinstance(packet, dict) and isinstance(packet.get("items"), list) else None


class _Facts:
    """The handful of packet facts the rules use, each with the id it came from."""

    def __init__(self, packet: dict[str, Any]) -> None:
        self.packet = packet
        self.by_section: dict[str, dict[str, Any]] = {
            item["section"]: item for item in packet["items"] if isinstance(item, dict)
        }
        self.asset_id = str(packet.get("asset_id", ""))
        self.time_left = packet.get("time_left_days")

    def id(self, section: str) -> str | None:
        item = self.by_section.get(section)
        return None if item is None else str(item["id"])

    def data(self, section: str) -> dict[str, Any]:
        item = self.by_section.get(section)
        return {} if item is None else dict(item.get("data") or {})

    # -- derived facts ---------------------------------------------------------

    @property
    def asset_type(self) -> str:
        return str(self.data("asset").get("type") or "asset")

    @property
    def criticality(self) -> float:
        value = self.data("asset").get("criticality")
        return float(value) if isinstance(value, int | float) else 0.0

    @property
    def residual(self) -> dict[str, Any]:
        return dict(self.data("residuals").get("summary") or {})

    @property
    def residual_above_baseline(self) -> bool:
        mean, std = self.residual.get("mean"), self.residual.get("std")
        if not isinstance(mean, int | float) or mean <= 0:
            return False
        if not isinstance(std, int | float) or std == 0:
            return True
        return mean >= _RESIDUAL_SIGNAL_SIGMAS * std

    @property
    def lightning_events(self) -> list[dict[str, Any]]:
        events = self.data("surge").get("events") or []
        return [e for e in events if e.get("surge_class") == "LIGHTNING_SURGE"]

    @property
    def motor_events(self) -> list[dict[str, Any]]:
        events = self.data("surge").get("events") or []
        return [e for e in events if e.get("surge_class") == "MOTOR_STARTUP"]

    @property
    def sensors(self) -> list[dict[str, Any]]:
        return list(self.data("sensor_health").get("sensors") or [])

    @property
    def untrusted(self) -> list[str]:
        return [str(s.get("sensor_id")) for s in self.sensors if s.get("trust") == "UNTRUSTED"]

    @property
    def suspect(self) -> list[str]:
        return [str(s.get("sensor_id")) for s in self.sensors if s.get("trust") == "SUSPECT"]

    @property
    def inspections(self) -> list[dict[str, Any]]:
        return list(self.data("inspections").get("records") or [])

    @property
    def flagged_inspection(self) -> dict[str, Any] | None:
        for record in reversed(self.inspections):
            if record.get("comparison_status") == "ANOMALOUS" or record.get("condition_worsened"):
                return record
        return None

    @property
    def coverage(self) -> dict[str, Any]:
        return self.data("coverage")

    @property
    def sufficient(self) -> bool:
        return bool(self.coverage.get("sufficient", True))

    @property
    def issue_kind(self) -> str:
        return str(self.data("issue").get("kind") or "")


def _claim(text: str, ids: list[str | None], strength: float) -> dict[str, Any]:
    return {
        "text": text,
        "evidence_ids": [i for i in ids if i],
        "strength": round(max(0.0, min(1.0, strength)), 2),
    }


def _fmt(value: Any, digits: int = 2) -> str:
    return f"{value:.{digits}f}" if isinstance(value, int | float) else "unknown"


def prosecutor(f: _Facts) -> dict[str, Any]:
    claims: list[dict[str, Any]] = []
    issue = f.data("issue")
    claims.append(
        _claim(
            f"The edge raised a {f.issue_kind or 'anomaly'} candidate on {f.asset_id} "
            f"with failure risk {_fmt(issue.get('failure_risk'))}.",
            [f.id("issue")],
            0.4 + 0.4 * float(issue.get("failure_risk") or 0.0),
        )
    )
    if f.residual_above_baseline:
        claims.append(
            _claim(
                f"Measured power runs {_fmt(f.residual.get('mean'))} kW above the baseline on "
                f"average over {f.residual.get('count')} readings (measured sensor data).",
                [f.id("residuals")],
                0.7,
            )
        )
    if f.issue_kind == "VIBRATION":
        claims.append(
            _claim(
                f"Vibration on {f.asset_id} has kept rising across operating cycles, the "
                "pattern of bearing or drive wear (measured sensor data).",
                [f.id("issue")],
                0.65,
            )
        )
    if f.lightning_events:
        surge = f.data("surge")
        claims.append(
            _claim(
                f"{len(f.lightning_events)} lightning surge(s) hit {f.asset_id}; cumulative dose "
                f"{_fmt(surge.get('asset_dose'))}, SPD {_fmt(surge.get('spd_consumed_pct'), 0)}% "
                "consumed (dose is a modelling assumption).",
                [f.id("surge")],
                0.6,
            )
        )
    flagged = f.flagged_inspection
    if flagged is not None:
        claims.append(
            _claim(
                f"The technician inspection of {str(flagged.get('recorded_at'))[:16].replace('T', ' ')} "
                "was flagged "
                f"({', '.join(flagged.get('flagged_fields') or []) or 'condition worsened'}); "
                "this is technician-reported data.",
                [f.id("inspections")],
                0.65,
            )
        )
    return {"role": "PROSECUTOR", "claims": claims[:4]}


def defence(f: _Facts) -> dict[str, Any]:
    claims: list[dict[str, Any]] = []
    count = f.residual.get("count") or 0
    minimum = f.coverage.get("minimum_readings")
    if not f.sufficient:
        claims.append(
            _claim(
                f"Only {count} baseline-scored readings are in the window (the minimum for an "
                f"automatic decision is {minimum}) and no inspection backs them up.",
                [f.id("residuals"), f.id("coverage")],
                0.7,
            )
        )
    elif not f.residual_above_baseline:
        claims.append(
            _claim(
                f"Measured power stays close to the baseline (mean residual "
                f"{_fmt(f.residual.get('mean'))} kW), consistent with normal load.",
                [f.id("residuals")],
                0.6,
            )
        )
    if not f.inspections:
        claims.append(
            _claim(
                "No technician has inspected this asset on record, so nothing on site "
                "confirms the fault.",
                [f.id("inspections")],
                0.5,
            )
        )
    if f.motor_events:
        claims.append(
            _claim(
                f"{len(f.motor_events)} recorded surge(s) were motor starts, which add no dose.",
                [f.id("surge")],
                0.4,
            )
        )
    if f.untrusted or f.suspect:
        claims.append(
            _claim(
                "Part of the data comes from sensors SensorDoctor does not fully trust: "
                f"{', '.join(f.untrusted + f.suspect)}.",
                [f.id("sensor_health")],
                0.6,
            )
        )
    if not claims:
        claims.append(
            _claim(
                "The surge dose behind any lightning claim is a modelling assumption, "
                "not a measured wear law.",
                [f.id("coverage") or f.id("surge")],
                0.3,
            )
        )
    return {"role": "DEFENCE", "claims": claims[:4]}


def witness(f: _Facts) -> dict[str, Any]:
    reasons: list[str] = []
    if f.untrusted:
        trust = "UNTRUSTED"
        reasons.append(f"SensorDoctor marks {', '.join(f.untrusted)} UNTRUSTED.")
    elif f.suspect or not f.sufficient:
        trust = "SUSPECT"
        if f.suspect:
            reasons.append(f"SensorDoctor marks {', '.join(f.suspect)} SUSPECT.")
        if not f.sufficient:
            reasons.append("Too few baseline-scored readings for a firm conclusion.")
    else:
        trust = "TRUSTED"
        reasons.append(
            f"All {len(f.sensors)} sensors on {f.asset_id} are TRUSTED"
            if f.sensors
            else "No sensor fault is recorded for this asset."
        )
    if f.inspections:
        reasons.append(
            f"{len(f.inspections)} technician inspection(s) are on record; they are reported "
            "by a person, not measured by the sensors."
        )
    missing = [str(m) for m in f.coverage.get("missing") or []]
    return {
        "trust": trust,
        "reasons": reasons,
        "evidence_ids": [i for i in (f.id("sensor_health"), f.id("coverage")) if i],
        "missing": missing,
    }


def judge(f: _Facts) -> dict[str, Any]:
    abnormal = f.residual_above_baseline or f.flagged_inspection is not None
    vibration = f.issue_kind == "VIBRATION"
    if f.lightning_events and abnormal:
        cause = "LIGHTNING_DAMAGE"
    elif abnormal or vibration:
        cause = "NORMAL_WEAR_FOULING"
    else:
        cause = "NORMAL_LOAD"
    supports = sum(
        [
            f.residual_above_baseline,
            f.flagged_inspection is not None,
            vibration,
            cause == "LIGHTNING_DAMAGE",
        ]
    )

    confidence = min(_CONFIDENCE_CEILING, _BASE_CONFIDENCE + _CONFIDENCE_PER_SUPPORT * supports)
    if not f.sufficient or f.untrusted:
        confidence = min(confidence, _CONFIDENCE_THIN_EVIDENCE)

    short = (
        isinstance(f.time_left, list) and f.time_left and f.time_left[0] <= _SHORT_TIME_LEFT_DAYS
    )
    if cause == "NORMAL_LOAD":
        priority = "LOW"
    elif f.criticality >= _HIGH_CRITICALITY and short:
        priority = "CRITICAL"
    elif f.criticality >= _HIGH_CRITICALITY or short:
        priority = "HIGH"
    else:
        priority = "MEDIUM"

    cited = [
        evidence_id
        for evidence_id, used in (
            (f.id("issue"), vibration),
            (f.id("residuals"), f.residual_above_baseline or cause == "NORMAL_LOAD"),
            (f.id("surge"), cause == "LIGHTNING_DAMAGE"),
            (f.id("inspections"), f.flagged_inspection is not None),
        )
        if evidence_id and used
    ]
    basis = {
        "LIGHTNING_DAMAGE": "lightning surges coincide with abnormal behaviour",
        "NORMAL_WEAR_FOULING": (
            "vibration has risen across operating cycles"
            if vibration and not abnormal
            else "the asset is drifting from its baseline without a surge cause"
        ),
        "NORMAL_LOAD": "the measured data stays close to normal operation",
    }[cause]
    reason = f"For {f.asset_id} ({f.asset_type}), {basis} ({', '.join(cited) or f.id('issue')})."
    if not f.sufficient:
        reason += f" The evidence is thin ({f.id('coverage')}), so a person should confirm."
    if f.untrusted:
        reason += f" Sensor data is UNTRUSTED ({f.id('sensor_health')})."

    by_type = _ACTIONS.get(cause, {})
    actions = list(by_type.get(f.asset_type) or by_type.get("default") or [])
    missing_evidence = [str(m) for m in (f.coverage.get("missing") or [])][:3]
    if not f.inspections:
        actions.append(f"Record an on-site inspection of {f.asset_id} on the technician phone.")
    return {
        "cause": cause,
        "confidence": round(confidence, 2),
        "priority": priority,
        "reason": reason,
        "actions": actions[:4],
        "time_left_days": f.time_left if f.time_left else None,
        "needs_human_confirmation": bool(f.untrusted) or not f.sufficient,
        "missing_evidence": missing_evidence,
    }


def answer(role: str, packet: dict[str, Any]) -> dict[str, Any] | None:
    """Build ``role``'s answer from ``packet``; ``None`` for roles not handled here."""
    facts = _Facts(packet)
    if role == "PROSECUTOR":
        return prosecutor(facts)
    if role == "DEFENCE":
        return defence(facts)
    if role == "WITNESS":
        return witness(facts)
    if role == "JUDGE":
        return judge(facts)
    return None
