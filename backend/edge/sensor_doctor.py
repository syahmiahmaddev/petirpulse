"""SensorDoctor at the edge: sensor checks before any machine reasoning (FR-SD-01..09, TDD 4.2).

Rule 4 of AI_CODING_RULES: check the sensor before blaming the machine. Every
reading passes through here first, and UNTRUSTED data never reaches the baseline,
the drift detector or the dose ledger (FR-SD-06).

Checks (defaults from ``config.yaml``):

=====================  ==========================================================
Flat line              value change below ``flatline_tolerance`` for
                       ``flatline_samples`` consecutive samples (FR-SD-01)
Missing data           a channel that is ``None``, or a whole reading absent
                       for longer than ``gap_multiplier`` x sampling interval
                       (FR-SD-02)
Out of range           a value outside the configured range for its type
                       (FR-SD-03)
Physical consistency   power differs from ``sqrt(3) x V x I x PF`` by more than
                       ``mismatch_tolerance`` (FR-SD-04)
Node silent            every asset on a node is silent: a link problem, never a
                       sensor fault (FR-SD-08)
=====================  ==========================================================

Trust (FR-SD-05): ``TRUSTED`` (no flag), ``SUSPECT`` (one soft flag),
``UNTRUSTED`` (a hard flag, or a soft flag repeated ``soft_flag_repeat_limit``
times). Out-of-range and flat line are hard flags: a flat line is by definition
already repeated, and a physically impossible value cannot be used at all. A
missing value and a power mismatch are soft flags until they repeat. A channel
that reads cleanly again returns to ``TRUSTED`` and its open ticket is closed by
the core, so a repaired sensor is not condemned forever.

Everything is a pure function of its arguments or of the tracker's own state: no
network, no database, no LLM (TR-AI-01, TR-ARC-02).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from shared.schemas.messages_v1 import RawReading, SensorStatus, TrustStatus

from backend.app.config import AppConfig

# Channels of a RawReading that SensorDoctor checks, in message order.
CHANNELS: tuple[str, ...] = ("power_kw", "voltage_v", "current_a", "vibration_mm_s", "temp_c")

# Channels an asset type does not carry at all: a fact of the equipment, not a
# tunable threshold. The simulator omits them, and so would a real meter.
ABSENT_CHANNELS: dict[str, frozenset[str]] = {
    "switchboard": frozenset({"vibration_mm_s"}),
}
TRUSTED: TrustStatus = "TRUSTED"
SUSPECT: TrustStatus = "SUSPECT"
UNTRUSTED: TrustStatus = "UNTRUSTED"
_TRUST_ORDER = {TRUSTED: 0, SUSPECT: 1, UNTRUSTED: 2}
THREE_PHASE = math.sqrt(3.0)  # line-to-line three-phase power


def worse(left: TrustStatus, right: TrustStatus) -> TrustStatus:
    """The less trusted of two statuses."""
    return left if _TRUST_ORDER[left] >= _TRUST_ORDER[right] else right


def range_check(channel: str, value: float | None, cfg: AppConfig) -> str | None:
    """FR-SD-03: reason when ``value`` is outside the configured range, else ``None``."""
    bounds = cfg.sensor_doctor.ranges.get(channel)
    if value is None or bounds is None:
        return None
    low, high = float(bounds[0]), float(bounds[1])
    if value < low or value > high:
        return f"{channel} {value} outside range [{low}, {high}]"
    return None


def flatline_check(previous: float | None, value: float | None, run: int, cfg: AppConfig) -> int:
    """FR-SD-01: new count of consecutive changes below ``flatline_tolerance``.

    ``run`` is the count carried from the previous sample. A change that is not
    below the tolerance resets the count to 0.
    """
    if previous is None or value is None:
        return 0
    if abs(value - previous) < cfg.sensor_doctor.flatline_tolerance:
        return run + 1
    return 0


def consistency_check(
    power_kw: float | None, voltage_v: float | None, current_a: float | None, cfg: AppConfig
) -> str | None:
    """FR-SD-04: reason when power and ``sqrt(3) x V x I x PF`` disagree.

    The simulator meters three-phase line current, so the single-phase product
    ``V x I`` the TDD quotes is off by ``sqrt(3)`` there; the comparison uses the
    three-phase form (recorded in docs/DECISIONS.md). Any missing channel means
    the check cannot run and says nothing.
    """
    if power_kw is None or voltage_v is None or current_a is None or power_kw <= 0:
        return None
    expected_kw = THREE_PHASE * voltage_v * current_a * cfg.sensor_doctor.power_factor / 1000.0
    mismatch = abs(power_kw - expected_kw) / power_kw
    if mismatch > cfg.sensor_doctor.mismatch_tolerance:
        return (
            f"power_kw {power_kw} differs from V x I x PF ({expected_kw:.3f}) "
            f"by {mismatch:.1%} > {cfg.sensor_doctor.mismatch_tolerance:.0%}"
        )
    return None


def _trust_for(hard: bool, soft_run: int, cfg: AppConfig) -> TrustStatus:
    if hard:
        return UNTRUSTED
    if soft_run >= cfg.sensor_doctor.soft_flag_repeat_limit:
        return UNTRUSTED
    return SUSPECT


@dataclass
class _ChannelState:
    last_value: float | None = None
    flat_run: int = 0
    soft_run: int = 0
    trust: TrustStatus = TRUSTED
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReadingCheck:
    """SensorDoctor's verdict on one reading."""

    asset_id: str
    node_id: str
    trust: dict[str, TrustStatus]
    reasons: dict[str, tuple[str, ...]]
    statuses: list[SensorStatus] = field(default_factory=list)

    @property
    def overall(self) -> TrustStatus:
        """Least trusted channel; what the summary carries as the reading's trust."""
        worst = TRUSTED
        for status in self.trust.values():
            worst = worse(worst, status)
        return worst

    def is_trusted(self, channel: str) -> bool:
        return self.trust.get(channel, TRUSTED) != UNTRUSTED


@dataclass
class SensorDoctorTracker:
    """Stateful SensorDoctor over a stream of readings (FR-SD-05, FR-SD-08).

    Feed every ``RawReading`` in arrival order. ``statuses`` on each check lists
    the ``SensorStatus`` messages whose trust changed, so the caller sends only
    changes upstream. Node silence is asked for separately with :meth:`silent_nodes`
    because it is about readings that did *not* arrive.
    """

    cfg: AppConfig
    _channels: dict[tuple[str, str], _ChannelState] = field(default_factory=dict)
    node_assets: dict[str, set[str]] = field(default_factory=dict)
    last_seen: dict[str, datetime] = field(default_factory=dict)

    def _absent_channels(self, asset_id: str) -> frozenset[str]:
        asset = self.cfg.assets.get(asset_id)
        if asset is None:
            return frozenset()
        return ABSENT_CHANNELS.get(asset.type, frozenset())

    def feed(self, reading: RawReading) -> ReadingCheck:
        """Check one reading and update the per-channel trust (FR-SD-01..05)."""
        doctor = self.cfg.sensor_doctor
        self.node_assets.setdefault(reading.node_id, set()).add(reading.asset_id)
        self.last_seen[reading.asset_id] = reading.ts

        consistency = consistency_check(
            reading.power_kw, reading.voltage_v, reading.current_a, self.cfg
        )
        trust: dict[str, TrustStatus] = {}
        reasons: dict[str, tuple[str, ...]] = {}
        statuses: list[SensorStatus] = []

        for channel in CHANNELS:
            value = getattr(reading, channel)
            key = (reading.asset_id, channel)
            if value is None and channel in self._absent_channels(reading.asset_id):
                # This kind of asset has no such meter (a switchboard has no
                # rotating load, so no vibration sensor). Not reporting it is not
                # a fault and must not mark the asset's sensors untrusted.
                continue
            state = self._channels.setdefault(key, _ChannelState())

            flags: list[str] = []
            hard = False
            if value is None:
                flags.append(f"{channel} value missing")
                state.soft_run += 1
                state.flat_run = 0
            else:
                state.flat_run = flatline_check(state.last_value, value, state.flat_run, self.cfg)
                state.last_value = value
                state.soft_run = 0
                out_of_range = range_check(channel, value, self.cfg)
                if out_of_range is not None:
                    flags.append(out_of_range)
                    hard = True
                if state.flat_run >= doctor.flatline_samples:
                    flags.append(
                        f"{channel} flat for {state.flat_run} samples "
                        f"(change < {doctor.flatline_tolerance})"
                    )
                    hard = True
                if channel == "power_kw" and consistency is not None:
                    flags.append(consistency)
                    state.soft_run += 1

            if flags:
                new_trust = _trust_for(hard, state.soft_run, self.cfg)
                state.reasons = tuple(flags)
            else:
                # A clean sample clears the flags: the sensor has recovered.
                new_trust = TRUSTED
                state.reasons = ()
            trust[channel] = new_trust
            if flags:
                reasons[channel] = state.reasons
            if new_trust != state.trust:
                statuses.append(self._status(reading, channel, new_trust, state.reasons))
                state.trust = new_trust

        return ReadingCheck(
            asset_id=reading.asset_id,
            node_id=reading.node_id,
            trust=trust,
            reasons=reasons,
            statuses=statuses,
        )

    def _status(
        self, reading: RawReading, channel: str, trust: TrustStatus, reasons: tuple[str, ...]
    ) -> SensorStatus:
        return SensorStatus(
            sensor_id=f"{reading.asset_id}:{channel}",
            node_id=reading.node_id,
            trust=trust,
            reasons=list(reasons),
        )

    def channel_trust(self, asset_id: str, channel: str) -> TrustStatus:
        """Current trust of one sensor channel; ``TRUSTED`` before it has been seen."""
        state = self._channels.get((asset_id, channel))
        return state.trust if state is not None else TRUSTED

    def silent_nodes(self, now: datetime, interval_minutes: float) -> dict[str, list[str]]:
        """FR-SD-08: nodes where every asset's last reading is older than the gap limit.

        Returns ``{node_id: [asset ids]}``. A node with some assets still
        reporting is not silent, however bad its other channels look.
        """
        limit = interval_minutes * 60.0 * self.cfg.sensor_doctor.gap_multiplier
        silent: dict[str, list[str]] = {}
        for node_id, assets in self.node_assets.items():
            quiet = [
                asset_id
                for asset_id in sorted(assets)
                if (now - self.last_seen[asset_id]).total_seconds() > limit
            ]
            if quiet and len(quiet) == len(assets):
                silent[node_id] = quiet
        return silent


__all__ = [
    "ABSENT_CHANNELS",
    "CHANNELS",
    "SUSPECT",
    "THREE_PHASE",
    "TRUSTED",
    "UNTRUSTED",
    "ReadingCheck",
    "SensorDoctorTracker",
    "consistency_check",
    "flatline_check",
    "range_check",
    "worse",
]
