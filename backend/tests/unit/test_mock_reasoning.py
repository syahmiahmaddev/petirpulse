"""The offline mock answers each asset from its own packet, never a canned verdict."""

from __future__ import annotations

import json
from typing import Any

import pytest

from backend.app.trial.llm.mock import MockLLMProvider
from backend.app.trial.llm.mock_reasoning import answer, packet_from_prompt
from backend.app.trial.schemas import Argument, Verdict, Witness


def _packet(
    asset_id: str,
    asset_type: str,
    *,
    residual_mean: float,
    lightning: int,
    kind: str = "DRIFT",
    untrusted: bool = False,
    sufficient: bool = True,
    inspections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    events = [{"surge_class": "LIGHTNING_SURGE"} for _ in range(lightning)]
    sections: list[tuple[str, dict[str, Any]]] = [
        ("issue", {"kind": kind, "failure_risk": 0.6}),
        ("asset", {"id": asset_id, "type": asset_type, "criticality": 0.5}),
        ("residuals", {"summary": {"count": 48, "mean": residual_mean, "std": 1.0}}),
        ("surge", {"events": events, "asset_dose": 3.0 * lightning, "spd_consumed_pct": 40.0}),
        (
            "sensor_health",
            {
                "sensors": [
                    {
                        "sensor_id": f"{asset_id}:power_kw",
                        "trust": "UNTRUSTED" if untrusted else "TRUSTED",
                    }
                ]
            },
        ),
        ("inspections", {"records": inspections or [], "count": len(inspections or [])}),
        ("coverage", {"sufficient": sufficient, "minimum_readings": 24, "missing": ["x"]}),
    ]
    return {
        "asset_id": asset_id,
        "time_left_days": None,
        "items": [
            {"id": f"E{i + 1}", "section": name, "summary": name, "data": data}
            for i, (name, data) in enumerate(sections)
        ],
    }


def _ids(packet: dict[str, Any]) -> set[str]:
    return {item["id"] for item in packet["items"]}


def test_each_asset_gets_its_own_verdict() -> None:
    chiller = _packet("CH-1", "chiller", residual_mean=5.0, lightning=3)
    switchboard = _packet("SB-1", "switchboard", residual_mean=0.0, lightning=0)
    pump = _packet("PU-2", "pump", residual_mean=0.0, lightning=0, kind="VIBRATION")

    assert answer("JUDGE", chiller)["cause"] == "LIGHTNING_DAMAGE"
    assert answer("JUDGE", switchboard)["cause"] == "NORMAL_LOAD"
    assert answer("JUDGE", pump)["cause"] == "NORMAL_WEAR_FOULING"
    for packet in (chiller, switchboard, pump):
        verdict = Verdict.model_validate(answer("JUDGE", packet))
        assert packet["asset_id"] in verdict.reason


@pytest.mark.parametrize("role", ["PROSECUTOR", "DEFENCE"])
def test_arguments_validate_and_cite_only_packet_ids(role: str) -> None:
    packet = _packet("PU-1", "pump", residual_mean=4.0, lightning=1)
    argument = Argument.model_validate(answer(role, packet))
    assert argument.claims
    for claim in argument.claims:
        assert set(claim.evidence_ids) <= _ids(packet)


def test_untrusted_sensor_or_thin_evidence_asks_for_a_person() -> None:
    untrusted = _packet("PU-1", "pump", residual_mean=4.0, lightning=0, untrusted=True)
    witness = Witness.model_validate(answer("WITNESS", untrusted))
    assert witness.trust == "UNTRUSTED"
    assert answer("JUDGE", untrusted)["needs_human_confirmation"] is True

    thin = _packet("SB-1", "switchboard", residual_mean=4.0, lightning=0, sufficient=False)
    assert answer("JUDGE", thin)["needs_human_confirmation"] is True


def test_flagged_inspection_is_cited_as_technician_data() -> None:
    record = {
        "recorded_at": "2026-01-20T08:00:00Z",
        "comparison_status": "ANOMALOUS",
        "flagged_fields": ["vibration_mm_s"],
    }
    packet = _packet("PU-1", "pump", residual_mean=0.0, lightning=0, inspections=[record])
    claims = answer("PROSECUTOR", packet)["claims"]
    assert any("technician-reported" in claim["text"] for claim in claims)


@pytest.mark.asyncio
async def test_provider_reads_the_packet_from_the_prompt() -> None:
    packet = _packet("SB-1", "switchboard", residual_mean=0.0, lightning=0)
    user = f"<evidence_packet>\n{json.dumps(packet)}\n</evidence_packet>"
    assert packet_from_prompt(user) == packet
    provider = MockLLMProvider(evidence_aware=True)
    payload, _ = await provider.complete_json("You are the Judge in SIDANG MESIN.", user, {}, 1.0)
    assert payload["cause"] == "NORMAL_LOAD"
    canned, _ = await MockLLMProvider().complete_json("You are the Judge.", user, {}, 1.0)
    assert canned["reason"].startswith("The packet does not show decisive damage")
