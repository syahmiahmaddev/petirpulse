"""The four SIDANG MESIN agents (TDD 5.2, FR-TR-01, FR-TR-05, FR-TR-06).

Each agent sees only the evidence packet (and, for the Judge, the three agent
outputs). Outputs are schema-validated and every cited evidence id must exist
in the packet. A rejected output gets exactly one retry with the validation
error appended, then the agent is marked failed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from backend.app.config import TrialConfig
from backend.app.trial.llm.base import LLMProvider, LLMProviderError, LLMUsage
from backend.app.trial.packet import EvidencePacket
from backend.app.trial.prompts import build_user_prompt, system_prompt
from backend.app.trial.prompts.roles import AgentRole
from backend.app.trial.schemas import (
    AgentFailure,
    Argument,
    Verdict,
    Witness,
)

T = TypeVar("T", bound=BaseModel)


class OutputValidationError(ValueError):
    """The model returned valid JSON but failed a trial guardrail."""


@dataclass(frozen=True)
class AgentRun(Generic[T]):
    """A successful agent call, with cumulative usage across attempts."""

    role: AgentRole
    output: T
    usage: LLMUsage
    attempts: int


class AgentFailureError(RuntimeError):
    """An agent failed after its retry; the orchestrator records the failure."""

    def __init__(self, failure: AgentFailure, usage: LLMUsage, attempts: int) -> None:
        super().__init__(failure.error)
        self.failure = failure
        self.usage = usage
        self.attempts = attempts


def _merge_usage(total: LLMUsage, call: LLMUsage) -> LLMUsage:
    return LLMUsage(
        model=call.model or total.model,
        tokens_in=total.tokens_in + call.tokens_in,
        tokens_out=total.tokens_out + call.tokens_out,
        latency_ms=round(total.latency_ms + call.latency_ms, 3),
    )


def _describe(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"])
            parts.append(f"{location}: {error['msg']}")
        return "; ".join(parts)
    return str(exc)


def _check_evidence_ids(ids: Sequence[str], allowed: set[str]) -> None:
    unknown = sorted(set(ids) - allowed)
    if unknown:
        raise OutputValidationError(f"unknown evidence ids: {', '.join(unknown)}")


def _validate_argument(output: Argument, role: AgentRole, allowed: set[str]) -> None:
    if output.role != role:
        raise OutputValidationError(f"expected role {role!r}, received {output.role!r}")
    for claim in output.claims:
        _check_evidence_ids(claim.evidence_ids, allowed)


def _validate_witness(output: Witness, allowed: set[str]) -> None:
    _check_evidence_ids(output.evidence_ids, allowed)


def _validate_verdict(output: Verdict, packet: EvidencePacket) -> None:
    if output.time_left_days != packet.time_left_days:
        raise OutputValidationError(
            "time_left_days must be copied from the packet: "
            f"expected {packet.time_left_days}, received {output.time_left_days}"
        )


async def _run_agent(
    provider: LLMProvider,
    role: AgentRole,
    cfg: TrialConfig,
    model_type: type[T],
    validator: Callable[[T], None],
    user_prompt: str,
) -> AgentRun[T]:
    prompt_version = cfg.prompt_version
    system = system_prompt(role, prompt_version)
    schema = model_type.model_json_schema()
    schema_text = json.dumps(schema, ensure_ascii=False, sort_keys=True)
    base_user = (
        f"{user_prompt}\n\nReturn JSON only, matching this JSON Schema exactly:\n{schema_text}"
    )

    attempts = 0
    total = LLMUsage()
    last_error = "unknown validation failure"
    for _ in range(1 + max(0, cfg.retries_per_call)):
        attempts += 1
        user = base_user
        if attempts > 1:
            user += (
                "\n\nYour previous response was rejected. Fix this error and "
                f"return corrected JSON only: {last_error}"
            )
        try:
            payload, usage = await provider.complete_json(
                system, user, schema, cfg.per_call_timeout_s
            )
            total = _merge_usage(total, usage)
            output = model_type.model_validate(payload)
            validator(output)
            return AgentRun(role=role, output=output, usage=total, attempts=attempts)
        except (LLMProviderError, ValidationError, OutputValidationError) as exc:
            last_error = _describe(exc)[:800]

    raise AgentFailureError(
        AgentFailure(role=role, error=last_error),
        usage=total,
        attempts=attempts,
    )


async def run_prosecutor(
    provider: LLMProvider,
    packet: EvidencePacket,
    cfg: TrialConfig,
) -> AgentRun[Argument]:
    """Argue that the asset has real damage."""
    return await _run_agent(
        provider=provider,
        role="PROSECUTOR",
        cfg=cfg,
        model_type=Argument,
        validator=lambda output: _validate_argument(output, "PROSECUTOR", packet.item_ids()),
        user_prompt=build_user_prompt("PROSECUTOR", packet),
    )


async def run_defence(
    provider: LLMProvider,
    packet: EvidencePacket,
    cfg: TrialConfig,
) -> AgentRun[Argument]:
    """Argue for a normal explanation."""
    return await _run_agent(
        provider=provider,
        role="DEFENCE",
        cfg=cfg,
        model_type=Argument,
        validator=lambda output: _validate_argument(output, "DEFENCE", packet.item_ids()),
        user_prompt=build_user_prompt("DEFENCE", packet),
    )


async def run_witness(
    provider: LLMProvider,
    packet: EvidencePacket,
    cfg: TrialConfig,
) -> AgentRun[Witness]:
    """Report whether the sensor data behind the case can be trusted."""
    return await _run_agent(
        provider=provider,
        role="WITNESS",
        cfg=cfg,
        model_type=Witness,
        validator=lambda output: _validate_witness(output, packet.item_ids()),
        user_prompt=build_user_prompt("WITNESS", packet),
    )


async def run_judge(
    provider: LLMProvider,
    packet: EvidencePacket,
    cfg: TrialConfig,
    *,
    prosecutor: Argument | None,
    defence: Argument | None,
    witness: Witness | None,
    failures: Sequence[AgentFailure] = (),
) -> AgentRun[Verdict]:
    """Weigh the available outputs and return a verdict (FR-TR-03, FR-TR-04).

    Confidence capping when an agent failed belongs to the orchestrator; this
    function only ensures the Judge was told which outputs are missing.
    """
    return await _run_agent(
        provider=provider,
        role="JUDGE",
        cfg=cfg,
        model_type=Verdict,
        validator=lambda output: _validate_verdict(output, packet),
        user_prompt=build_user_prompt(
            "JUDGE",
            packet,
            prosecutor=prosecutor,
            defence=defence,
            witness=witness,
            failures=failures,
        ),
    )
