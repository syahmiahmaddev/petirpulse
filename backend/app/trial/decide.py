"""Deterministic disposition rules (TDD 5.4, ADR-2, FR-TR-09, FR-TR-10).

The LLM chooses a cause. This module chooses the disposition. These rules
override whatever the LLM says and are the only path that may create a work
order.
"""

from __future__ import annotations

from backend.app.config import TrialConfig
from backend.app.trial.schemas import Cause, Disposition, Verdict, Witness

WORK_ORDER_CAUSES = (Cause.LIGHTNING_DAMAGE, Cause.NORMAL_WEAR_FOULING)


def range_too_wide(time_left_days: tuple[int, int] | None, max_range_ratio: float) -> bool:
    """FR-TR-10: flag a predicted range wider than a ratio of its midpoint."""
    if time_left_days is None:
        return False
    low, high = time_left_days
    midpoint = (low + high) / 2
    if midpoint <= 0:
        return False
    return (high - low) / midpoint > max_range_ratio


def decide(
    verdict: Verdict,
    witness: Witness,
    cfg: TrialConfig,
) -> tuple[Disposition, bool]:
    """Return ``(disposition, review_flag)`` exactly as TDD 5.4.

    The cause still routes SENSOR_FAULT to a sensor ticket and LINK_DOWN to a
    connectivity ticket in the orchestrator; here both are MONITOR so that no
    work order can be created by them.
    """
    review_flag = range_too_wide(verdict.time_left_days, cfg.max_range_ratio)

    if witness.trust == "UNTRUSTED" or verdict.needs_human_confirmation:
        return Disposition.HUMAN_REVIEW, review_flag

    if verdict.confidence < cfg.min_confidence:
        return Disposition.MONITOR, review_flag

    if verdict.cause in WORK_ORDER_CAUSES:
        return Disposition.WORK_ORDER, review_flag

    return Disposition.MONITOR, review_flag
