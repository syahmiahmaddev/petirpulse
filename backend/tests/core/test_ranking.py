"""Ranking engine unit tests (FR-RK-01..05, FR-RK-07 review flag, TDD 4.5).

Every expectation is computed from ``config.yaml``, never from numbers typed
into the test, so a changed weight moves the test with it (TR-ARC-06).
"""

from __future__ import annotations

from typing import Any

import pytest

from backend.app.config import load_config
from backend.app.ranking import (
    RankInput,
    dose_fraction,
    failure_threshold_kw,
    needs_review,
    rank,
    residual_severity,
    sort_ranked,
    trend_slope,
)

RATED_KW = 350.0


@pytest.fixture(scope="module")
def cfg() -> Any:
    return load_config()


def test_failure_threshold_is_a_share_of_rated_power(cfg: Any) -> None:
    """FR-RK-01: the failure threshold is ``failure_threshold_excess_pct`` of rated."""
    pct = cfg.chillersense.failure_threshold_excess_pct
    assert failure_threshold_kw(RATED_KW, cfg) == pytest.approx(RATED_KW * pct / 100.0)


def test_residual_severity_scales_excess_against_the_threshold(cfg: Any) -> None:
    severity = residual_severity(failure_threshold_kw(RATED_KW, cfg), RATED_KW, cfg)
    assert severity == pytest.approx(1.0)
    half = residual_severity(failure_threshold_kw(RATED_KW, cfg) / 2, RATED_KW, cfg)
    assert half == pytest.approx(0.5)
    # Beyond the threshold the asset has failed; the term stops at 1.
    assert residual_severity(failure_threshold_kw(RATED_KW, cfg) * 4, RATED_KW, cfg) == 1.0


def test_residual_severity_without_rated_power_is_zero(cfg: Any) -> None:
    assert residual_severity(25.0, 0.0, cfg) == 0.0


@pytest.mark.parametrize(
    ("consumed", "expected"),
    [(None, 0.0), (0.0, 0.0), (50.0, 0.5), (100.0, 1.0), (250.0, 1.0)],
)
def test_dose_fraction(consumed: float | None, expected: float) -> None:
    """FR-RK-01: unknown SPD state is 0, otherwise the consumed share, capped at 1."""
    assert dose_fraction(consumed) == pytest.approx(expected)


def test_trend_slope_is_one_drift_window_over_the_threshold(cfg: Any) -> None:
    """FR-RK-03: the trend term is what one drift window adds, over the threshold."""
    drift_days = cfg.chillersense.drift_days
    threshold = failure_threshold_kw(RATED_KW, cfg)
    per_day = threshold / drift_days
    assert trend_slope(per_day, RATED_KW, cfg) == pytest.approx(1.0)
    assert trend_slope(per_day / 4, RATED_KW, cfg) == pytest.approx(0.25)
    assert trend_slope(0.0, RATED_KW, cfg) == 0.0
    assert trend_slope(per_day * 10, RATED_KW, cfg) == 1.0


def test_rank_combines_the_terms_with_the_configured_weights(cfg: Any) -> None:
    """FR-RK-01, FR-RK-04: every term is computed, blended and scored."""
    candidate = RankInput(
        excess_kw=35.0,
        trend_kw_per_day=2.0,
        rated_kw=RATED_KW,
        criticality=0.9,
        spd_consumed_pct=40.0,
    )
    result = rank(candidate, cfg)
    blend = cfg.ranking.failure_risk_blend
    weights = cfg.ranking.weights

    expected_severity = residual_severity(candidate.excess_kw, RATED_KW, cfg)
    expected_slope = trend_slope(candidate.trend_kw_per_day, RATED_KW, cfg)
    assert result.residual_severity == pytest.approx(expected_severity)
    assert result.dose_fraction == pytest.approx(0.4)
    assert result.trend_slope == pytest.approx(expected_slope)
    assert result.failure_risk == pytest.approx(
        blend["residual_severity"] * expected_severity
        + blend["dose_fraction"] * 0.4
        + blend["trend_slope"] * expected_slope
    )
    assert result.tenant_impact == pytest.approx(0.9)
    assert result.energy_waste == pytest.approx(35.0 / RATED_KW)
    assert result.score == pytest.approx(
        weights["failure_risk"] * result.failure_risk
        + weights["tenant_impact"] * 0.9
        + weights["energy_waste"] * result.energy_waste
    )
    for name in ("residual_severity", "dose_fraction", "trend_slope", "failure_risk", "score"):
        assert 0.0 <= getattr(result, name) <= 1.0, name


def test_weights_come_from_config_not_code(cfg: Any) -> None:
    """TR-ARC-06: a different weight must give a different score."""
    candidate = RankInput(
        excess_kw=35.0,
        trend_kw_per_day=2.0,
        rated_kw=RATED_KW,
        criticality=0.9,
        spd_consumed_pct=40.0,
    )
    tuned = cfg.model_copy(
        update={"ranking": cfg.ranking.model_copy(update={"weights": {"tenant_impact": 1.0}})}
    )
    assert rank(candidate, tuned).score == pytest.approx(0.9)
    assert rank(candidate, cfg).score != pytest.approx(rank(candidate, tuned).score)


def test_energy_waste_is_capped_and_safe_without_rated_power(cfg: Any) -> None:
    huge = RankInput(
        excess_kw=1e6, trend_kw_per_day=0.0, rated_kw=10.0, criticality=0.0, spd_consumed_pct=None
    )
    assert rank(huge, cfg).energy_waste == 1.0
    unrated = RankInput(
        excess_kw=5.0, trend_kw_per_day=0.0, rated_kw=0.0, criticality=0.0, spd_consumed_pct=None
    )
    assert rank(unrated, cfg).energy_waste == 0.0


def test_sort_is_by_score_then_failure_risk(cfg: Any) -> None:
    """FR-RK-05: best score first; equal scores go to the higher failure risk."""

    def scored(excess: float, spd: float | None, criticality: float) -> Any:
        return rank(
            RankInput(
                excess_kw=excess,
                trend_kw_per_day=0.0,
                rated_kw=RATED_KW,
                criticality=criticality,
                spd_consumed_pct=spd,
            ),
            cfg,
        )

    low = scored(5.0, None, 0.1)
    high = scored(60.0, 90.0, 0.9)
    # Same score by construction (criticality only), different failure risk.
    flat_a = scored(0.0, None, 0.5)
    flat_b = scored(0.0, None, 0.5)
    assert flat_a.score == pytest.approx(flat_b.score)

    ordered = sort_ranked([low, high, flat_a])
    assert ordered[0] is high
    assert ordered[-1] is low

    # Score tie: the riskier candidate is ranked first.
    riskier = cfg.model_copy(
        update={"ranking": cfg.ranking.model_copy(update={"weights": {"failure_risk": 0.0}})}
    )
    tie_low = rank(RankInput(1.0, 0.0, RATED_KW, 0.5, None), riskier)
    tie_high = rank(RankInput(80.0, 0.0, RATED_KW, 0.5, None), riskier)
    assert tie_low.score == pytest.approx(tie_high.score)
    assert tie_high.failure_risk > tie_low.failure_risk
    assert sort_ranked([tie_low, tie_high])[0] is tie_high


def test_sort_keeps_input_order_on_a_full_tie(cfg: Any) -> None:
    a = rank(RankInput(1.0, 0.0, RATED_KW, 0.5, None), cfg)
    b = rank(RankInput(1.0, 0.0, RATED_KW, 0.5, None), cfg)
    assert sort_ranked([a, b]) == [a, b]


def test_review_flag_when_the_time_left_range_is_too_wide(cfg: Any) -> None:
    """FR-RK-07 / TDD 4.5: range wider than ``max_range_ratio`` of its midpoint."""
    ratio = cfg.trial.max_range_ratio
    midpoint = 100.0
    half_width = midpoint * ratio / 2.0
    assert needs_review(100.0 - half_width + 0.001, 100.0 + half_width, cfg) is False
    assert needs_review(100.0 - half_width, 100.0 + half_width + 0.001, cfg) is True
    assert needs_review(10.0, 11.0, cfg) is False
    assert needs_review(None, 11.0, cfg) is False
    assert needs_review(0.0, 0.0, cfg) is False
