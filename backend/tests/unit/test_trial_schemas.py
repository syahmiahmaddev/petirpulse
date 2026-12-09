"""Schema tests for SIDANG MESIN (TDD 5.3, FR-TR-05, FR-TR-07, FR-TR-08)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.app.trial.schemas import (
    Argument,
    Cause,
    Claim,
    Disposition,
    Verdict,
    Witness,
)


def test_cause_and_disposition_values_are_fixed() -> None:
    assert {cause.value for cause in Cause} == {
        "LIGHTNING_DAMAGE",
        "NORMAL_WEAR_FOULING",
        "NORMAL_LOAD",
        "SENSOR_FAULT",
        "LINK_DOWN",
    }
    assert {disposition.value for disposition in Disposition} == {
        "WORK_ORDER",
        "MONITOR",
        "HUMAN_REVIEW",
    }


def test_valid_verdict_round_trips() -> None:
    verdict = Verdict(
        cause="LIGHTNING_DAMAGE",
        confidence=0.8,
        priority="HIGH",
        reason="Surge dose and residual drift agree (E4, E5).",
        actions=["Inspect the drive"],
        time_left_days=(10, 20),
        needs_human_confirmation=False,
    )
    assert verdict.cause is Cause.LIGHTNING_DAMAGE
    assert verdict.time_left_days == (10, 20)


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_confidence_must_be_between_zero_and_one(confidence: float) -> None:
    with pytest.raises(ValidationError):
        Verdict(
            cause="NORMAL_LOAD",
            confidence=confidence,
            priority="LOW",
            reason="r",
            actions=[],
            needs_human_confirmation=False,
        )


def test_claim_strength_bounds_and_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Claim(text="t", evidence_ids=["E1"], strength=2)
    with pytest.raises(ValidationError):
        Argument(
            role="PROSECUTOR",
            claims=[],
            ground_truth="LIGHTNING_DAMAGE",
        )


def test_witness_and_argument_roles() -> None:
    witness = Witness(trust="SUSPECT", reasons=["flatline"], evidence_ids=["E6"])
    assert witness.trust == "SUSPECT"
    argument = Argument(
        role="DEFENCE", claims=[Claim(text="normal load", evidence_ids=["E7"], strength=0.4)]
    )
    assert argument.role == "DEFENCE"
