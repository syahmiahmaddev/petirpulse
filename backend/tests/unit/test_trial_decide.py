"""Deterministic disposition tests (TDD 5.4, AT-06, AT-07, AT-08, AT-09)."""

from __future__ import annotations

import pytest

from backend.app.config import TrialConfig
from backend.app.trial.decide import decide, range_too_wide
from backend.app.trial.schemas import Cause, Disposition, Verdict, Witness

CFG = TrialConfig(min_confidence=0.60, max_range_ratio=1.0)
TRUSTED = Witness(trust="TRUSTED", reasons=[], evidence_ids=["E6"])
UNTRUSTED = Witness(trust="UNTRUSTED", reasons=["flatline"], evidence_ids=["E6"])


def verdict(
    cause: Cause = Cause.LIGHTNING_DAMAGE,
    confidence: float = 0.8,
    time_left_days: tuple[int, int] | None = None,
    needs_human_confirmation: bool = False,
) -> Verdict:
    return Verdict(
        cause=cause,
        confidence=confidence,
        priority="HIGH",
        reason="reason",
        actions=["inspect"],
        time_left_days=time_left_days,
        needs_human_confirmation=needs_human_confirmation,
    )


def test_at06_damage_with_confidence_creates_work_order() -> None:
    disposition, review = decide(verdict(confidence=0.8), TRUSTED, CFG)
    assert disposition is Disposition.WORK_ORDER
    assert review is False


def test_at08_low_confidence_monitors_without_work_order() -> None:
    disposition, review = decide(
        verdict(cause=Cause.NORMAL_WEAR_FOULING, confidence=0.5), TRUSTED, CFG
    )
    assert disposition is Disposition.MONITOR
    assert review is False


def test_at09_untrusted_witness_gives_human_review() -> None:
    disposition, _ = decide(verdict(confidence=0.99), UNTRUSTED, CFG)
    assert disposition is Disposition.HUMAN_REVIEW


def test_judge_can_request_human_review() -> None:
    disposition, _ = decide(verdict(confidence=0.95, needs_human_confirmation=True), TRUSTED, CFG)
    assert disposition is Disposition.HUMAN_REVIEW


def test_at07_wide_range_adds_review_flag() -> None:
    disposition, review = decide(verdict(time_left_days=(10, 40)), TRUSTED, CFG)
    assert disposition is Disposition.WORK_ORDER
    assert review is True


def test_narrow_range_does_not_set_review_flag() -> None:
    assert range_too_wide((10, 25), 1.0) is False
    assert range_too_wide(None, 1.0) is False
    assert range_too_wide((0, 0), 1.0) is False


@pytest.mark.parametrize(
    "cause",
    [Cause.SENSOR_FAULT, Cause.LINK_DOWN, Cause.NORMAL_LOAD],
)
def test_ticket_and_log_causes_never_create_work_orders(cause: Cause) -> None:
    disposition, _ = decide(verdict(cause=cause, confidence=0.95), TRUSTED, CFG)
    assert disposition is Disposition.MONITOR


def test_review_flag_is_computed_even_for_monitor() -> None:
    disposition, review = decide(verdict(confidence=0.2, time_left_days=(10, 40)), TRUSTED, CFG)
    assert disposition is Disposition.MONITOR
    assert review is True
