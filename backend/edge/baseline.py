"""ChillerSense baseline and drift at the edge (FR-CS-01..08, TDD 4.3).

Baseline (FR-CS-01). One Ridge regression per asset predicts expected power from
outdoor temperature, occupancy and hour of day (encoded as sine and cosine so
midnight is next to 23:00). It is trained on the first ``training_days`` of
healthy data: trusted, non-startup readings only (FR-SD-06, FR-CS-03). The
training period is assumed healthy; the edge has no other way to know.

Residual (FR-CS-02): ``residual = actual - expected``, in kW, for trusted
non-startup hours. ``sigma`` is the standard deviation of the residuals on the
training period.

Drift rule (FR-CS-05): a day qualifies when its mean residual exceeds
``k_sigma x sigma``. A candidate is raised once ``drift_days`` consecutive days
qualify. The daily mean is used rather than single hours because roughly one hour
in twenty exceeds two sigma by chance alone; three such hours on three
consecutive days would otherwise look like drift. A hot afternoon is explained by
the baseline, so its residual stays small and no candidate is raised (FR-CS-04).

Vibration rule (FR-CS-06): the slope of vibration over one operating cycle
(``vibration_window_hours``) is positive and larger than ``k_sigma`` times its
standard error for ``vibration_cycles`` consecutive cycles. The significance test
matters: a healthy pump's vibration follows its load cycle, and an untested slope
is positive about half the time by noise alone.

Excess power (FR-CS-07): ``excess_kw = max(0, mean residual over the drift window)``.

Projection (FR-CS-08): a straight line through the daily mean residuals gives the
day the excess reaches ``failure_threshold_excess_pct`` of rated power, with a
prediction interval from the fit's standard error. That interval is the time-left
range in days. A flat or falling trend gives no range rather than a made-up one.

Everything here is arithmetic over the readings it has seen: no network, no
database, no LLM (TR-AI-01, TR-ARC-02).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from statistics import NormalDist

import numpy as np
from shared.schemas.messages_v1 import AnomalyCandidate, RawReading
from sklearn.linear_model import Ridge

from backend.app.config import AppConfig


def as_utc(ts: datetime) -> datetime:
    """Naive values are assumed UTC (the storage convention), never local time."""
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def features_for(reading: RawReading, previous_occupancy: float | None) -> list[float] | None:
    """Model inputs for one reading, or ``None`` when a context value is missing.

    Besides outdoor temperature, occupancy and hour of day (FR-CS-01), the
    previous sample's occupancy is an input: a building's thermal mass makes
    chiller power follow occupancy with a delay. Without it the Ridge fit leaves a
    systematic hourly error of about 22 kW on CH-1 in the simulator data, which
    inflates ``sigma`` and hides real drift. With it the residual is at the
    measurement noise floor (about 2.7 kW).

    The first reading of an asset has no previous occupancy, so it returns
    ``None``: it is neither trained on nor scored. Substituting the current
    occupancy there is wrong precisely when the chiller is switching on (the
    building is already occupied but the machine is still ramping up), and one
    such sample in the training set triples ``sigma`` and hides real drift
    (fail safe: one unscored reading, not a blind baseline).
    """
    if reading.outdoor_temp_c is None or reading.occupancy is None or previous_occupancy is None:
        return None
    hour = as_utc(reading.ts).hour + as_utc(reading.ts).minute / 60.0
    angle = 2.0 * math.pi * hour / 24.0
    return [
        reading.outdoor_temp_c,
        reading.occupancy,
        previous_occupancy,
        math.sin(angle),
        math.cos(angle),
    ]


@dataclass(frozen=True)
class BaselineModel:
    """A fitted baseline: standardised Ridge regression plus the training sigma."""

    n_samples: int
    sigma: float
    coef: np.ndarray
    intercept: float
    feature_mean: np.ndarray
    feature_scale: np.ndarray

    def predict(self, features: list[float]) -> float:
        x = (np.asarray(features, dtype=float) - self.feature_mean) / self.feature_scale
        return float(self.intercept + float(x @ self.coef))


def fit_baseline(rows: list[tuple[list[float], float]], cfg: AppConfig) -> BaselineModel:
    """Fit the Ridge baseline on ``(features, power_kw)`` rows (FR-CS-01)."""
    x = np.asarray([row[0] for row in rows], dtype=float)
    y = np.asarray([row[1] for row in rows], dtype=float)
    feature_mean = x.mean(axis=0)
    spread = x.std(axis=0)
    feature_scale = np.where(spread > 0, spread, 1.0)
    xs = (x - feature_mean) / feature_scale
    model = Ridge(alpha=cfg.chillersense.ridge_alpha)
    model.fit(xs, y)
    residuals = y - model.predict(xs)
    sigma = float(residuals.std(ddof=1)) if len(y) > 1 else 0.0
    return BaselineModel(
        n_samples=len(y),
        # A zero sigma would make every positive residual "drift"; keep a floor at
        # the float scale of the data so the rule stays finite.
        sigma=max(sigma, 1e-9),
        coef=np.asarray(model.coef_, dtype=float),
        intercept=float(model.intercept_),
        feature_mean=feature_mean,
        feature_scale=feature_scale,
    )


def fit_line(xs: list[float], ys: list[float]) -> tuple[float, float, float, float, float, float]:
    """Least-squares line ``y = a + b x`` with its standard error.

    Returns ``(a, b, x_mean, sxx, residual_sigma, n)``. ``b`` is 0 with fewer than
    two distinct ``x`` values.
    """
    n = len(xs)
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    if n < 2:
        return (float(y[0]) if n else 0.0), 0.0, float(x[0]) if n else 0.0, 0.0, 0.0, n
    x_mean = float(x.mean())
    sxx = float(((x - x_mean) ** 2).sum())
    if sxx <= 0:
        return float(y.mean()), 0.0, x_mean, 0.0, float(y.std(ddof=1)), n
    b = float(((x - x_mean) * (y - y.mean())).sum() / sxx)
    a = float(y.mean() - b * x_mean)
    residual_sigma = float((y - (a + b * x)).std(ddof=1))
    return a, b, x_mean, sxx, residual_sigma, n


def project_time_left(
    daily_means: list[float], now_day: float, threshold_kw: float, cfg: AppConfig
) -> tuple[float | None, float | None]:
    """FR-CS-08: days until the fitted residual trend reaches ``threshold_kw``.

    Returns ``(low, high)`` in days from ``now_day``, or ``(None, None)`` when the
    trend is flat or falling. ``high`` is the later date: a larger excess takes
    longer to reach. The range is the crossing day plus or minus the prediction
    standard error of the fit at that day, widened to ``prediction_interval``.
    """
    if len(daily_means) < 2 or threshold_kw <= 0:
        return None, None
    xs = [float(i) for i in range(len(daily_means))]
    a, b, x_mean, sxx, residual_sigma, n = fit_line(xs, daily_means)
    if b <= 0 or sxx <= 0:
        return None, None
    z = NormalDist().inv_cdf(0.5 + cfg.chillersense.prediction_interval / 2.0)
    crossing = (threshold_kw - a) / b
    # Standard regression prediction error at the crossing day.
    standard_error = residual_sigma * math.sqrt(1.0 + 1.0 / n + (crossing - x_mean) ** 2 / sxx)
    margin = z * standard_error / b
    return max(0.0, crossing - margin - now_day), max(0.0, crossing + margin - now_day)


@dataclass
class _DayTotals:
    residual_sum: float = 0.0
    count: int = 0

    @property
    def mean(self) -> float:
        return self.residual_sum / self.count if self.count else 0.0


@dataclass(frozen=True)
class ChillerResult:
    """What ChillerSense made of one reading."""

    expected: float | None
    residual: float | None
    sigma: float | None
    candidates: list[AnomalyCandidate] = field(default_factory=list)


@dataclass
class ChillerSenseTracker:
    """Per-asset baseline, drift and vibration tracking over a reading stream."""

    cfg: AppConfig
    rated_kw: float
    model: BaselineModel | None = None
    _training: list[tuple[list[float], float]] = field(default_factory=list)
    _first_day: date | None = None
    _days: dict[int, _DayTotals] = field(default_factory=dict)
    _current_day: int | None = None
    _drift_raised: bool = False
    _vibration_window: deque[float] = field(default_factory=deque)
    _vibration_positive_cycles: int = 0
    _vibration_raised: bool = False
    _previous_occupancy: float | None = None

    @property
    def is_trained(self) -> bool:
        return self.model is not None

    def _day_index(self, ts: datetime) -> int:
        day = as_utc(ts).date()
        if self._first_day is None:
            self._first_day = day
        return (day - self._first_day).days

    def feed(
        self,
        reading: RawReading,
        power_trusted: bool,
        vibration_trusted: bool | None = None,
    ) -> ChillerResult:
        """Score one reading; train, then detect (FR-CS-01..08).

        Power and vibration are judged separately: a pump whose power meter has
        dropped out still has a trustworthy vibration sensor, and bearing wear
        on it must still be caught (AT-09). ``vibration_trusted`` defaults to
        ``power_trusted`` for callers that only know one status.
        """
        if vibration_trusted is None:
            vibration_trusted = power_trusted
        cs = self.cfg.chillersense
        day = self._day_index(reading.ts)
        previous_occupancy = self._previous_occupancy
        if reading.occupancy is not None:
            self._previous_occupancy = reading.occupancy

        if self.model is None:
            usable = power_trusted and not reading.startup_flag
            features = features_for(reading, previous_occupancy) if usable else None
            if features is not None and reading.power_kw is not None:
                self._training.append((features, reading.power_kw))
            if day >= cs.training_days and len(self._training) >= 2:
                # The training period is over: fit once, on what was collected.
                self.model = fit_baseline(self._training, self.cfg)
                self._training = []
            else:
                return ChillerResult(expected=None, residual=None, sigma=None)

        candidates: list[AnomalyCandidate] = []
        expected: float | None = None
        residual: float | None = None
        sigma = self.model.sigma

        # A day change closes the previous day: evaluate drift and vibration there.
        if self._current_day is not None and day != self._current_day:
            candidates.extend(self._close_day(self._current_day, reading))
        self._current_day = day

        features = features_for(reading, previous_occupancy)
        if features is not None and reading.power_kw is not None:
            expected = self.model.predict(features)
        if (
            expected is not None
            and reading.power_kw is not None
            and power_trusted
            and not reading.startup_flag
        ):
            # FR-CS-03: startup hours and UNTRUSTED data are excluded (FR-CS-02).
            residual = reading.power_kw - expected
            totals = self._days.setdefault(day, _DayTotals())
            totals.residual_sum += residual
            totals.count += 1

        if vibration_trusted and not reading.startup_flag and reading.vibration_mm_s is not None:
            self._vibration_window.append(reading.vibration_mm_s)
            while len(self._vibration_window) > self._vibration_window_len():
                self._vibration_window.popleft()

        return ChillerResult(
            expected=expected, residual=residual, sigma=sigma, candidates=candidates
        )

    def _vibration_window_len(self) -> int:
        """Samples in one operating cycle, from the window length and sampling interval."""
        minutes = self.cfg.simulation.interval_minutes
        return max(3, int(self.cfg.chillersense.vibration_window_hours * 60 / max(minutes, 1)))

    def _close_day(self, day: int, reading: RawReading) -> list[AnomalyCandidate]:
        """End-of-day evaluation: drift over the last days and the vibration slope."""
        cs = self.cfg.chillersense
        candidates: list[AnomalyCandidate] = []
        recent = [self._days.get(d) for d in range(day - cs.drift_days + 1, day + 1)]
        complete = [d for d in recent if d is not None and d.count > 0]
        if len(complete) == cs.drift_days:
            means = [d.mean for d in complete]
            drifting = all(m > cs.k_sigma * self.model.sigma for m in means)
            if drifting and not self._drift_raised:
                candidates.append(self._drift_candidate(day, means, reading))
            self._drift_raised = drifting
        elif self._drift_raised:
            # A day with no usable data breaks the run: fail safe, stop claiming drift.
            self._drift_raised = False

        if len(self._vibration_window) == self._vibration_window_len():
            if self._vibration_slope_is_positive():
                self._vibration_positive_cycles += 1
            else:
                # A non-significant cycle breaks the run and re-arms the rule.
                self._vibration_positive_cycles = 0
                self._vibration_raised = False
            if (
                self._vibration_positive_cycles >= cs.vibration_cycles
                and not self._vibration_raised
            ):
                candidates.append(self._vibration_candidate(day, reading))
                self._vibration_raised = True

        # Keep only the days the drift window can still need.
        keep_from = day - cs.drift_days
        for key in [k for k in self._days if k < keep_from]:
            del self._days[key]

        return candidates

    def _vibration_slope_is_positive(self) -> bool:
        """FR-CS-06: slope over one cycle is positive beyond ``k_sigma`` standard errors."""
        cs = self.cfg.chillersense
        ys = list(self._vibration_window)
        xs = [float(i) for i in range(len(ys))]
        _, b, _, sxx, residual_sigma, n = fit_line(xs, ys)
        if sxx <= 0 or n < 3:
            return False
        standard_error = residual_sigma / math.sqrt(sxx)
        if standard_error <= 0.0:
            # A perfect straight line has no residual scatter. Fall back to a
            # numerical floor so rounding noise (a slope of ~1e-17) is not read as
            # a rise, while any real slope still passes.
            standard_error = abs(float(np.mean(ys))) * 1e-9
        return b > cs.k_sigma * standard_error

    def _drift_candidate(
        self, day: int, means: list[float], reading: RawReading
    ) -> AnomalyCandidate:
        cs = self.cfg.chillersense
        window_start_day = day - cs.drift_days + 1
        excess = max(0.0, float(np.mean(means)))
        _, trend, *_ = fit_line([float(i) for i in range(len(means))], means)
        threshold_kw = cs.failure_threshold_excess_pct / 100.0 * self.rated_kw
        low, high = project_time_left(means, float(day), threshold_kw, self.cfg)
        first = self._first_day
        window_start = (
            datetime(first.year, first.month, first.day, tzinfo=UTC)
            + timedelta(days=window_start_day)
            if first
            else as_utc(reading.ts)
        )
        window_end = as_utc(reading.ts)
        return AnomalyCandidate(
            asset_id=reading.asset_id,
            kind="DRIFT",
            window_start=window_start,
            window_end=window_end,
            excess_kw=excess,
            residual_stats={
                "sigma": self.model.sigma,
                "k_sigma": cs.k_sigma,
                "drift_days": cs.drift_days,
                "daily_mean_residuals_kw": [round(m, 4) for m in means],
                "threshold_kw": threshold_kw,
            },
            trend=float(trend),
            time_left_low=low,
            time_left_high=high,
        )

    def _vibration_candidate(self, day: int, reading: RawReading) -> AnomalyCandidate:
        cs = self.cfg.chillersense
        first = self._first_day
        start_day = day - cs.vibration_cycles + 1
        window_start = (
            datetime(first.year, first.month, first.day, tzinfo=UTC) + timedelta(days=start_day)
            if first
            else as_utc(reading.ts)
        )
        return AnomalyCandidate(
            asset_id=reading.asset_id,
            kind="VIBRATION",
            window_start=window_start,
            window_end=as_utc(reading.ts),
            excess_kw=0.0,
            residual_stats={
                "cycles": cs.vibration_cycles,
                "vibration_window_hours": cs.vibration_window_hours,
                "latest_vibration_mm_s": reading.vibration_mm_s,
            },
            trend=0.0,
            time_left_low=None,
            time_left_high=None,
        )


__all__ = [
    "BaselineModel",
    "ChillerResult",
    "ChillerSenseTracker",
    "as_utc",
    "features_for",
    "fit_baseline",
    "fit_line",
    "project_time_left",
]
