"""Agent tests using recorded provider responses (FR-TR-05, FR-TR-06, TR-QA-02)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest

from backend.app.config import TrialConfig
from backend.app.trial.agents import (
    AgentFailureError,
    run_defence,
    run_judge,
    run_prosecutor,
    run_witness,
)
from backend.app.trial.llm.base import LLMProviderError, LLMUsage
from backend.app.trial.packet import EvidenceItem, EvidencePacket
from backend.app.trial.schemas import AgentFailure, Argument

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
CFG = TrialConfig(
    per_call_timeout_s=5,
    retries_per_call=1,
    prompt_version="v1",
)

PROSECUTOR = {
    "role": "PROSECUTOR",
    "claims": [{"text": "damage", "evidence_ids": ["E1"], "strength": 0.7}],
}
DEFENCE = {
    "role": "DEFENCE",
    "claims": [{"text": "normal load", "evidence_ids": ["E1"], "strength": 0.4}],
}
WITNESS = {"trust": "SUSPECT", "reasons": ["gap"], "evidence_ids": ["E6"]}
JUDGE = {
    "cause": "NORMAL_LOAD",
    "confidence": 0.5,
    "priority": "LOW",
    "reason": "No decisive damage (E1).",
    "actions": ["Continue monitoring."],
    "time_left_days": None,
    "needs_human_confirmation": False,
}


def make_packet(time_left: tuple[int, int] | None = None) -> EvidencePacket:
    return EvidencePacket(
        issue_id=7,
        asset_id="CH-1",
        generated_at=NOW,
        window_start=NOW,
        window_end=NOW,
        time_left_days=time_left,
        items=[
            EvidenceItem(id="E1", section="issue", summary="Anomaly raised."),
            EvidenceItem(id="E6", section="sensor_health", summary="Sensor health."),
        ],
    )


class RecordingProvider:
    """Protocol-compatible provider that records prompts and replays responses."""

    name = "recording"
    model = "recording-v1"

    def __init__(self, responses: Sequence[dict[str, Any] | Exception | str]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        timeout: float,
    ) -> tuple[dict[str, Any], LLMUsage]:
        self.calls.append(
            {"system": system, "user": user, "schema": json_schema, "timeout": timeout}
        )
        if not self.responses:
            raise LLMProviderError("recording exhausted")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            raise LLMProviderError(item)
        return item, LLMUsage(model=self.model, tokens_in=10, tokens_out=5, latency_ms=1)


@pytest.mark.asyncio
async def test_prosecutor_valid_output_first_attempt() -> None:
    provider = RecordingProvider([PROSECUTOR])
    run = await run_prosecutor(provider, make_packet(), CFG)
    assert run.output.role == "PROSECUTOR"
    assert run.attempts == 1
    assert run.usage.tokens_in == 10
    assert "You are the Prosecutor" in provider.calls[0]["system"]
    assert "JSON Schema" in provider.calls[0]["user"]


@pytest.mark.asyncio
async def test_invalid_json_retries_with_error_appended() -> None:
    provider = RecordingProvider(["not json", PROSECUTOR])
    run = await run_prosecutor(provider, make_packet(), CFG)
    assert run.attempts == 2
    assert "previous response was rejected" in provider.calls[1]["user"]
    assert "not json" in provider.calls[1]["user"]


@pytest.mark.asyncio
async def test_invalid_twice_marks_agent_failed() -> None:
    provider = RecordingProvider(["not json", "still not json"])
    with pytest.raises(AgentFailureError) as raised:
        await run_prosecutor(provider, make_packet(), CFG)
    assert raised.value.failure.role == "PROSECUTOR"
    assert raised.value.attempts == 2
    assert "not json" in raised.value.failure.error


@pytest.mark.asyncio
async def test_unknown_evidence_id_is_rejected_then_retried() -> None:
    bad = {
        "role": "PROSECUTOR",
        "claims": [{"text": "invented", "evidence_ids": ["E99"], "strength": 0.9}],
    }
    provider = RecordingProvider([bad, PROSECUTOR])
    run = await run_prosecutor(provider, make_packet(), CFG)
    assert run.attempts == 2
    assert run.usage.tokens_in == 20
    assert "unknown evidence ids: E99" in provider.calls[1]["user"]


@pytest.mark.asyncio
async def test_unknown_evidence_twice_fails() -> None:
    bad = {
        "role": "PROSECUTOR",
        "claims": [{"text": "invented", "evidence_ids": ["E99"], "strength": 0.9}],
    }
    with pytest.raises(AgentFailureError, match="unknown evidence ids"):
        await run_prosecutor(RecordingProvider([bad, bad]), make_packet(), CFG)


@pytest.mark.asyncio
async def test_wrong_argument_role_is_rejected() -> None:
    with pytest.raises(AgentFailureError, match="expected role 'PROSECUTOR'"):
        await run_prosecutor(RecordingProvider([DEFENCE, DEFENCE]), make_packet(), CFG)


@pytest.mark.asyncio
async def test_defence_and_witness_validate_their_own_schemas() -> None:
    defence = await run_defence(RecordingProvider([DEFENCE]), make_packet(), CFG)
    witness = await run_witness(RecordingProvider([WITNESS]), make_packet(), CFG)
    assert defence.output.role == "DEFENCE"
    assert witness.output.trust == "SUSPECT"


@pytest.mark.asyncio
async def test_witness_unknown_evidence_id_is_rejected() -> None:
    bad = {"trust": "UNTRUSTED", "reasons": ["gap"], "evidence_ids": ["E99"]}
    with pytest.raises(AgentFailureError, match="unknown evidence ids: E99"):
        await run_witness(RecordingProvider([bad, bad]), make_packet(), CFG)


@pytest.mark.asyncio
async def test_judge_accepts_time_left_copied_from_packet() -> None:
    judged = {**JUDGE, "time_left_days": [10, 40]}
    run = await run_judge(
        RecordingProvider([judged]),
        make_packet((10, 40)),
        CFG,
        prosecutor=None,
        defence=None,
        witness=None,
    )
    assert run.output.time_left_days == (10, 40)


@pytest.mark.asyncio
async def test_judge_invented_time_left_is_rejected() -> None:
    invented = {**JUDGE, "time_left_days": [9, 40]}
    with pytest.raises(AgentFailureError, match="time_left_days must be copied"):
        await run_judge(
            RecordingProvider([invented, invented]),
            make_packet((10, 40)),
            CFG,
            prosecutor=None,
            defence=None,
            witness=None,
        )


@pytest.mark.asyncio
async def test_judge_prompt_reports_failed_and_missing_agents() -> None:
    provider = RecordingProvider([JUDGE])
    await run_judge(
        provider,
        make_packet(),
        CFG,
        prosecutor=None,
        defence=Argument.model_validate(DEFENCE),
        witness=None,
        failures=[AgentFailure(role="WITNESS", error="timeout after retry")],
    )
    user = provider.calls[0]["user"]
    assert "WITNESS: MISSING (failed: timeout after retry)" in user
    assert "PROSECUTOR: MISSING (not provided)" in user
    assert "You are the Judge" in provider.calls[0]["system"]
    assert provider.calls[0]["schema"]["title"] == "Verdict"


@pytest.mark.asyncio
async def test_agent_timeout_is_retried() -> None:
    provider = RecordingProvider([LLMProviderError("timed out"), PROSECUTOR])
    run = await run_prosecutor(provider, make_packet(), CFG)
    assert run.attempts == 2
    assert "timed out" in provider.calls[1]["user"]


def test_agent_prompts_are_data_delimited() -> None:
    packet = make_packet()
    prompt = json.dumps(packet.as_json())
    assert "ground_truth" not in prompt
    assert "scenario" not in prompt
