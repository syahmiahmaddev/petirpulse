"""Pydantic schemas for the SIDANG MESIN trial (TDD 5.3, FR-TR-05, FR-TR-07).

The LLM returns JSON that must validate against these models. Any evidence id
referenced here is checked against the evidence packet before it is accepted
(FR-TR-06). These models contain no ground-truth fields by design.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Cause(str, Enum):
    """Verdict causes (AI_CODING_RULES section 1, FR-TR-08)."""

    LIGHTNING_DAMAGE = "LIGHTNING_DAMAGE"
    NORMAL_WEAR_FOULING = "NORMAL_WEAR_FOULING"
    NORMAL_LOAD = "NORMAL_LOAD"
    SENSOR_FAULT = "SENSOR_FAULT"
    LINK_DOWN = "LINK_DOWN"


class Disposition(str, Enum):
    """Deterministic dispositions (TDD 5.4, ADR-2)."""

    WORK_ORDER = "WORK_ORDER"
    MONITOR = "MONITOR"
    HUMAN_REVIEW = "HUMAN_REVIEW"


class Claim(BaseModel):
    """One argued claim citing evidence packet ids."""

    model_config = ConfigDict(extra="forbid")

    text: str
    evidence_ids: list[str]
    strength: float = Field(ge=0, le=1)


class Argument(BaseModel):
    """Prosecutor or Defence output."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["PROSECUTOR", "DEFENCE"]
    claims: list[Claim]


class Witness(BaseModel):
    """Sensor Witness output: can the data behind this case be trusted?"""

    model_config = ConfigDict(extra="forbid")

    trust: Literal["TRUSTED", "SUSPECT", "UNTRUSTED"]
    reasons: list[str]
    evidence_ids: list[str]
    # Data the case needs that the packet does not hold, or holds unreliably.
    missing: list[str] = Field(default_factory=list)


class Verdict(BaseModel):
    """Judge output. The LLM proposes a cause; decide() picks the disposition."""

    model_config = ConfigDict(extra="forbid")

    cause: Cause
    confidence: float = Field(ge=0, le=1)
    priority: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    reason: str
    actions: list[str]
    time_left_days: tuple[int, int] | None = None
    needs_human_confirmation: bool
    # Further inspection or information that would settle the case.
    missing_evidence: list[str] = Field(default_factory=list)


class AgentFailure(BaseModel):
    """Recorded when an agent fails after its retry (FR-TR-05)."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["PROSECUTOR", "DEFENCE", "WITNESS", "JUDGE"]
    error: str
