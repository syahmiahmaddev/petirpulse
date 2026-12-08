"""Surge dose and SPD budget at the edge (FR-SG-04 to FR-SG-07, TDD 4.4).

**Modelling assumption.** This dose model and the SPD capacity in
``config/config.yaml`` are prototype-scale modelling units, not validated
engineering values (AI_CODING_RULES §4). The numbers are useful for ranking and
for demoing an SPD budget; they must never be presented as a measurement.

Per LIGHTNING_SURGE event only (FR-SG-04)::

    increment      = (peak_v / ref_v) ** p * (duration_us / duration_factor_ref_us)
    dose_asset    += increment * exposure_weight(asset)
    dose_spd      += increment
    spd_consumed_pct = 100 * dose_spd / spd_capacity

MOTOR_STARTUP never adds dose (FR-SG-02) and UNKNOWN events are counted only
(FR-SG-03) — both are handled here by refusing to accumulate them, so a caller
cannot dose them by accident.

Everything is pure arithmetic over an immutable ledger snapshot: no database, no
network, no globals, no LLM (TR-AI-01, TR-ARC-02).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from shared.schemas.messages_v1 import DoseUpdate, RawSurgeEvent, SurgeClass

from backend.app.config import AppConfig
from backend.edge.surge import LIGHTNING_SURGE, SurgeClassification

DEFAULT_EXPOSURE_WEIGHT = 1.0


def dose_increment(event: RawSurgeEvent, cfg: AppConfig) -> float:
    """TDD 4.4 impulse dose increment for one event (modelling assumption).

    ``(peak_v / ref_v) ** exponent_p`` scales with the square of the peak over
    the reference voltage, and ``duration_us / duration_factor_ref_us`` is the
    duration factor. Both constants come from ``cfg.surge`` (TR-ARC-06).
    """
    surge = cfg.surge
    if surge.ref_v <= 0 or surge.duration_factor_ref_us <= 0:
        raise ValueError("surge.ref_v and surge.duration_factor_ref_us must be positive")
    peak_ratio = event.peak_v / surge.ref_v
    duration_factor = event.duration_us / surge.duration_factor_ref_us
    return (peak_ratio**surge.exponent_p) * duration_factor


def exposure_weight(asset_id: str, cfg: AppConfig) -> float:
    """Per-asset exposure weight from config; ``1.0`` when the asset is unknown."""
    asset = cfg.assets.get(asset_id)
    if asset is None or asset.exposure_weight is None:
        return DEFAULT_EXPOSURE_WEIGHT
    return float(asset.exposure_weight)


def spd_id_for(asset_id: str, cfg: AppConfig) -> str | None:
    """The SPD protecting an asset (``assets.<id>.spd``), ``None`` when unmapped."""
    asset = cfg.assets.get(asset_id)
    return asset.spd if asset is not None else None


def spd_capacity(spd_id: str, cfg: AppConfig) -> float | None:
    """Configured capacity of an SPD model unit; ``None`` when absent or non-positive."""
    asset = cfg.assets.get(spd_id)
    if asset is None or not asset.capacity:
        return None
    capacity = float(asset.capacity)
    return capacity if capacity > 0 else None


def spd_status(consumed_pct: float, cfg: AppConfig) -> str:
    """``CRITICAL`` / ``WARNING`` / ``OK`` from the configured thresholds (FR-SG-05)."""
    if consumed_pct >= cfg.surge.spd_critical_pct:
        return "CRITICAL"
    if consumed_pct >= cfg.surge.spd_warning_pct:
        return "WARNING"
    return "OK"


def spd_consumed_pct(dose_spd: float, spd_id: str, cfg: AppConfig) -> float | None:
    """Percentage of the SPD budget consumed by ``dose_spd``; ``None`` if unknown."""
    capacity = spd_capacity(spd_id, cfg)
    if capacity is None:
        return None
    return 100.0 * dose_spd / capacity


def spd_alert(dose_spd: float, spd_id: str, cfg: AppConfig) -> str:
    """Status label for an SPD given its accumulated dose (FR-SG-05).

    ``UNKNOWN`` when the SPD has no configured capacity: with no budget there is
    nothing to compare against, and claiming ``OK`` would hide a missing value
    (AI_CODING_RULES §0 rule 3: fail safe, never fail loud — and never reassure
    on absent data).
    """
    consumed = spd_consumed_pct(dose_spd, spd_id, cfg)
    if consumed is None:
        return "UNKNOWN"
    return spd_status(consumed, cfg)


@dataclass(frozen=True)
class DoseTotals:
    """Dose held by one asset and by the SPD protecting it."""

    dose_asset: float = 0.0
    dose_spd: float = 0.0
    events_dosed: int = 0
    events_ignored: int = 0


@dataclass(frozen=True)
class DoseLedger:
    """Immutable dose state (FR-SG-04: survives restarts when persisted upstream).

    Frozen so a caller cannot mutate shared state behind another caller's back;
    :meth:`apply` returns a new ledger with one more event applied.
    """

    cfg: AppConfig
    asset_totals: dict[str, DoseTotals] = field(default_factory=dict)
    spd_totals: dict[str, DoseTotals] = field(default_factory=dict)

    # -- queries -------------------------------------------------------------

    def asset_dose(self, asset_id: str) -> float:
        totals = self.asset_totals.get(asset_id)
        return totals.dose_asset if totals else 0.0

    def spd_dose(self, spd_id: str) -> float:
        totals = self.spd_totals.get(spd_id)
        return totals.dose_spd if totals else 0.0

    def spd_consumed_pct(self, spd_id: str) -> float | None:
        """Percentage of the SPD budget consumed; ``None`` without a capacity."""
        capacity = spd_capacity(spd_id, self.cfg)
        if capacity is None:
            return None
        return 100.0 * self.spd_dose(spd_id) / capacity

    def spd_remaining_pct(self, spd_id: str) -> float | None:
        consumed = self.spd_consumed_pct(spd_id)
        return None if consumed is None else max(0.0, 100.0 - consumed)

    def spd_alert(self, spd_id: str) -> str:
        """``CRITICAL`` / ``WARNING`` / ``OK`` for the SPD; ``UNKNOWN`` with no capacity."""
        return spd_alert(self.spd_dose(spd_id), spd_id, self.cfg)

    # -- mutation ------------------------------------------------------------

    def apply(
        self, event: RawSurgeEvent, classification: SurgeClassification
    ) -> tuple[DoseLedger, float]:
        """Apply one event, returning the new ledger and this event's increment.

        Zero increment (and an unchanged ledger copy) for ``MOTOR_STARTUP`` and
        ``UNKNOWN``: FR-SG-02 and FR-SG-03 make those non-dosing by definition.
        """
        if classification.cls != LIGHTNING_SURGE:
            return self._count_only(event.asset_id), 0.0

        increment = dose_increment(event, self.cfg)
        asset_id = event.asset_id
        weight = exposure_weight(asset_id, self.cfg)
        spd_id = spd_id_for(asset_id, self.cfg)

        asset_totals = dict(self.asset_totals)
        previous = asset_totals.get(asset_id, DoseTotals())
        asset_totals[asset_id] = replace(
            previous,
            dose_asset=previous.dose_asset + increment * weight,
            events_dosed=previous.events_dosed + 1,
        )

        spd_totals = dict(self.spd_totals)
        if spd_id is not None:
            previous_spd = spd_totals.get(spd_id, DoseTotals())
            spd_totals[spd_id] = replace(
                previous_spd,
                dose_spd=previous_spd.dose_spd + increment,
                events_dosed=previous_spd.events_dosed + 1,
            )

        return replace(self, asset_totals=asset_totals, spd_totals=spd_totals), increment

    def _count_only(self, asset_id: str) -> DoseLedger:
        """Record a non-dosing event so counts stay honest (FR-SG-02, FR-SG-03)."""
        asset_totals = dict(self.asset_totals)
        previous = asset_totals.get(asset_id, DoseTotals())
        asset_totals[asset_id] = replace(previous, events_ignored=previous.events_ignored + 1)
        return replace(self, asset_totals=asset_totals)

    # -- presentation --------------------------------------------------------

    def update_for(self, asset_id: str) -> DoseUpdate:
        """`DoseUpdate` message for one asset, with its SPD budget (FR-SG-06)."""
        spd_id = spd_id_for(asset_id, self.cfg)
        consumed = self.spd_consumed_pct(spd_id) if spd_id else None
        return DoseUpdate(
            asset_id=asset_id,
            dose=self.asset_dose(asset_id),
            spd_consumed_pct=consumed,
        )


def new_ledger(cfg: AppConfig) -> DoseLedger:
    """Empty ledger bound to the given config."""
    return DoseLedger(cfg=cfg)


def dose_for_event(
    event: RawSurgeEvent, surge_class: SurgeClass, cfg: AppConfig
) -> float:
    """Increment for one event without touching a ledger (``0.0`` unless lightning)."""
    if surge_class != LIGHTNING_SURGE:
        return 0.0
    return dose_increment(event, cfg)


__all__ = [
    "DEFAULT_EXPOSURE_WEIGHT",
    "DoseLedger",
    "DoseTotals",
    "dose_for_event",
    "dose_increment",
    "exposure_weight",
    "new_ledger",
    "spd_alert",
    "spd_capacity",
    "spd_consumed_pct",
    "spd_id_for",
    "spd_status",
]
