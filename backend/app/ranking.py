"""Ranking engine: pure arithmetic over candidate features (FR-RK-01..05, TDD 4.5).

Every weight and threshold comes from ``config.yaml`` (TR-ARC-06); nothing here
reads the database or the network.

Terms (each 0 to 1):

``residual_severity``
    Excess power as a share of the configured failure threshold
    (``failure_threshold_excess_pct`` of rated power), capped at 1.
``dose_fraction``
    Share of the protecting SPD's capacity consumed; 0 when unknown.
``trend_slope``
    The share of the failure threshold the daily trend would add over one drift
    window (``drift_days``), capped at 1.
``failure_risk``
    ``failure_risk_blend`` weighted sum of the three terms above.
``tenant_impact``
    The asset's configured criticality (FR-RK-02).
``energy_waste``
    ``excess_kw / rated_kw`` capped at 1 (FR-RK-03).
``score``
    ``weights`` weighted sum of failure risk, tenant impact and energy waste
    (FR-RK-04). Issues sort by score, then by failure risk (FR-RK-05).

The TDD names the terms but not their normalisation; the choices above are
recorded in ``docs/DECISIONS.md``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from backend.app.config import AppConfig


def _clip(value: float) -> float:
    if math.isnan(value):
        return 0.0
    return min(1.0, max(0.0, float(value)))


def failure_threshold_kw(rated_kw: float, cfg: AppConfig) -> float:
    """Excess power at which the asset is judged to have failed (config)."""
    return cfg.chillersense.failure_threshold_excess_pct / 100.0 * float(rated_kw)


def residual_severity(excess_kw: float, rated_kw: float, cfg: AppConfig) -> float:
    threshold = failure_threshold_kw(rated_kw, cfg)
    if threshold <= 0:
        # Without a rated power the excess cannot be scaled; do not inflate it.
        return 0.0
    return _clip(excess_kw / threshold)


def dose_fraction(spd_consumed_pct: float | None) -> float:
    if spd_consumed_pct is None:
        return 0.0
    return _clip(float(spd_consumed_pct) / 100.0)


def trend_slope(trend_kw_per_day: float, rated_kw: float, cfg: AppConfig) -> float:
    threshold = failure_threshold_kw(rated_kw, cfg)
    if threshold <= 0:
        return 0.0
    return _clip(trend_kw_per_day * cfg.chillersense.drift_days / threshold)


@dataclass(frozen=True)
class RankInput:
    """The features of one anomaly candidate and its asset."""

    excess_kw: float
    trend_kw_per_day: float
    rated_kw: float
    criticality: float
    spd_consumed_pct: float | None


@dataclass(frozen=True)
class RankResult:
    residual_severity: float
    dose_fraction: float
    trend_slope: float
    failure_risk: float
    tenant_impact: float
    energy_waste: float
    score: float


def rank(candidate: RankInput, cfg: AppConfig) -> RankResult:
    """FR-RK-01..04: compute every ranking term for one candidate."""
    severity = residual_severity(candidate.excess_kw, candidate.rated_kw, cfg)
    dose = dose_fraction(candidate.spd_consumed_pct)
    slope = trend_slope(candidate.trend_kw_per_day, candidate.rated_kw, cfg)
    blend = cfg.ranking.failure_risk_blend
    risk = _clip(
        blend.get("residual_severity", 0.0) * severity
        + blend.get("dose_fraction", 0.0) * dose
        + blend.get("trend_slope", 0.0) * slope
    )
    impact = _clip(candidate.criticality)
    waste = _clip(candidate.excess_kw / candidate.rated_kw) if candidate.rated_kw > 0 else 0.0
    weights = cfg.ranking.weights
    total = _clip(
        weights.get("failure_risk", 0.0) * risk
        + weights.get("tenant_impact", 0.0) * impact
        + weights.get("energy_waste", 0.0) * waste
    )
    return RankResult(
        residual_severity=severity,
        dose_fraction=dose,
        trend_slope=slope,
        failure_risk=risk,
        tenant_impact=impact,
        energy_waste=waste,
        score=total,
    )


def sort_ranked(items: list[RankResult]) -> list[RankResult]:
    """FR-RK-05: by score, then by failure risk; ties keep their input order."""
    return sorted(items, key=lambda item: (-item.score, -item.failure_risk))


def needs_review(time_left_low: float | None, time_left_high: float | None, cfg: AppConfig) -> bool:
    """TDD 4.5: a time-left range wider than ``max_range_ratio`` of its midpoint."""
    if time_left_low is None or time_left_high is None:
        return False
    midpoint = (float(time_left_low) + float(time_left_high)) / 2.0
    if midpoint <= 0:
        return False
    return (float(time_left_high) - float(time_left_low)) > cfg.trial.max_range_ratio * midpoint


__all__ = [
    "RankInput",
    "RankResult",
    "dose_fraction",
    "failure_threshold_kw",
    "needs_review",
    "rank",
    "residual_severity",
    "sort_ranked",
    "trend_slope",
]
