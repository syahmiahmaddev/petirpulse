"""Deterministic, offline mock LLM provider (TR-AI-09, section 3.5).

Mock outputs are allowed for unit tests and offline development only. The
orchestrator records ``mock=true`` so the UI can label them "mock". This
provider must never be used to build ``cached/verdicts.json``.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from backend.app.trial.llm import mock_reasoning
from backend.app.trial.llm.base import LLMProviderError, LLMUsage

_ROLE_MARKERS = {
    "PROSECUTOR": "you are the prosecutor",
    "DEFENCE": "you are the defence",
    "WITNESS": "you are the sensor witness",
    "JUDGE": "you are the judge",
    "SUMMARY": "technician summary",
}

_DEFAULT_RESPONSES: dict[str, dict[str, Any]] = {
    "PROSECUTOR": {
        "role": "PROSECUTOR",
        "claims": [
            {
                "text": "The evidence is consistent with real equipment damage.",
                "evidence_ids": ["E1"],
                "strength": 0.6,
            }
        ],
    },
    "DEFENCE": {
        "role": "DEFENCE",
        "claims": [
            {
                "text": "The evidence is also consistent with normal operation.",
                "evidence_ids": ["E1"],
                "strength": 0.4,
            }
        ],
    },
    "WITNESS": {
        "trust": "TRUSTED",
        "reasons": ["Sensor health evidence is available in the packet."],
        "evidence_ids": ["E1"],
    },
    "JUDGE": {
        "cause": "NORMAL_LOAD",
        "confidence": 0.5,
        "priority": "LOW",
        "reason": "The packet does not show decisive damage (E1).",
        "actions": ["Continue monitoring the asset."],
        "time_left_days": None,
        "needs_human_confirmation": False,
    },
    "SUMMARY": {
        "summary_en": "English summary.",
        "summary_ms": "Ringkasan Melayu.",
    },
}


def role_from_system(system: str) -> str:
    """Identify the agent role from its system prompt (prompts are versioned)."""
    lowered = system.lower()
    for role, marker in _ROLE_MARKERS.items():
        if marker in lowered:
            return role
    raise LLMProviderError("mock provider could not identify the agent role")


class MockLLMProvider:
    """Deterministic provider with optional scripted responses for failure tests."""

    is_mock = True

    def __init__(
        self,
        responses: Mapping[str, Sequence[Mapping[str, Any] | Exception]] | None = None,
        model: str = "mock-v1",
        default_evidence_id: str = "E1",
        evidence_aware: bool = False,
    ) -> None:
        # evidence_aware: answer from the packet in the prompt (mock_reasoning)
        # instead of the canned defaults. The app's offline mode turns it on;
        # unit tests keep the canned answers.
        self.evidence_aware = evidence_aware
        self.model = model
        self.name = "mock"
        self._responses = {role: list(script) for role, script in (responses or {}).items()}
        self._default_evidence_id = default_evidence_id

    async def complete_json(
        self,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        timeout: float,
    ) -> tuple[dict[str, Any], LLMUsage]:
        del json_schema, timeout  # the mock does not call a network service
        role = role_from_system(system)
        scripted = self._responses.get(role)
        if scripted:
            item = scripted.pop(0)
            if isinstance(item, Exception):
                raise item
            if isinstance(item, str):
                raise LLMProviderError("mock response is not valid JSON")
            payload = copy.deepcopy(dict(item))
        else:
            payload = None
            if self.evidence_aware:
                packet = mock_reasoning.packet_from_prompt(user)
                if packet is not None:
                    payload = mock_reasoning.answer(role, packet)
            if payload is None:
                payload = self._default_response(role)

        usage = LLMUsage(
            model=self.model,
            tokens_in=max(1, len(system + user) // 4),
            tokens_out=max(1, len(str(payload)) // 4),
            latency_ms=0.0,
        )
        return payload, usage

    def _default_response(self, role: str) -> dict[str, Any]:
        payload = copy.deepcopy(_DEFAULT_RESPONSES[role])
        # Point every default citation at an item the caller knows exists.
        if "claims" in payload:
            for claim in payload["claims"]:
                claim["evidence_ids"] = [self._default_evidence_id]
        elif role == "WITNESS":
            payload["evidence_ids"] = [self._default_evidence_id]
        elif role == "JUDGE":
            payload["reason"] = (
                f"The packet does not show decisive damage ({self._default_evidence_id})."
            )
        return payload
