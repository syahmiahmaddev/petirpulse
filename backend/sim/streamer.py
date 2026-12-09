"""Deterministic tick engine behind ``GET /state`` and ``WS /stream`` (FR-SIM-06).

One *tick* = one simulation sample interval (60 min by default). All messages for
a tick are produced from a single child RNG seeded by ``(seed, tick index)``, so:

* the same seed and the same scenario/control calls always give identical bytes,
  whatever the wall-clock timing of the clients;
* control calls (scenario, repair, link, clock) never shift the noise of later
  ticks (FR-SIM-05, FR-SIM-10);
* pausing only stops the scheduler; a reader that comes back later replays the
  ticks it missed from the in-memory backlog.

Nothing here writes ground truth: that happens in ``backend.sim.main`` through
``record_ground_truth()`` only (FR-SIM-09, TR-ARC-05).
"""

from __future__ import annotations

import json
import math
import threading
from collections import deque
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from shared.schemas.messages_v1 import NodeHeartbeat, RawReading, RawSurgeEvent, Strike

from backend.sim.clock import SimClock
from backend.sim.faults import (
    GRADED_KINDS,
    FaultWindow,
    apply_to_reading,
    effect_on_base_series,
)
from backend.sim.generator import (
    SIM_DEFAULTS,
    Generator,
    SimConfig,
    StrikeRecord,
    SurgeRecord,
    sub_stream,
)
from backend.sim.scenarios import ScenarioSpec, load_scenario, scenario_anchor

LinkValue = str  # "UP" | "DEGRADED" | "DOWN"

# How new a strike must be to also produce a surge event in the same tick.
STRIKE_TICK_TS_FLOOR = timedelta(minutes=1)


def _tick_key(index: int) -> str:
    return f"tick:{index}"


# Upper bound on frames per tick (readings, heartbeats, strikes, surges for every
# asset and node), used only to size the backlog.
MESSAGES_PER_TICK_BOUND = 64


class SimEngine:
    """Holds the generator, the clock, the active scenario, the faults and the link state."""

    def __init__(
        self,
        config: SimConfig,
        *,
        app_config: Any | None = None,
        start_ts: datetime | None = None,
        backlog: int | None = None,
        ground_truth_recorder: Any | None = None,
    ) -> None:
        self.config = config
        self.generator = Generator(config, start_ts=start_ts, app_config=app_config)
        self.clock = SimClock(
            start_ts=self.generator.start_ts,
            speed=config.default_speed_hours_per_second,
            playing=bool(config.default_speed_hours_per_second > 0),
        )
        # Flat message backlog per tick: a reader replays it message by message so a
        # client that falls behind (or a paused/stepped demo) never starves one tick.
        # By default it holds the whole simulated window: a fast-forward generates
        # every tick it skips at once, and a bound smaller than that silently
        # dropped the edge's training data (14 days is ~5k messages). The window
        # is small (30 days x 24 ticks x a dozen frames), so memory is no issue.
        if backlog is None:
            backlog = max(4096, self.generator.n * MESSAGES_PER_TICK_BOUND)
        self._backlog: deque[tuple[int, dict[str, Any]]] = deque(maxlen=backlog)
        # The clock endpoints advance the engine on a worker thread while the
        # stream reads the backlog on the event loop. Iterating a deque that
        # another thread is extending raises RuntimeError, which used to close the
        # stream silently and make the edge skip every tick it had not read yet.
        self._backlog_lock = threading.Lock()
        self._last_tick: int = -1
        self._record_ground_truth = ground_truth_recorder

        # Mutable scenario state.
        self.scenario: ScenarioSpec | None = None
        self.faults: list[FaultWindow] = []
        self.extra_surges: list[SurgeRecord] = []
        self.hot_afternoon: tuple[datetime, datetime, float] | None = None
        self.link_state: dict[str, LinkValue] = {node: "UP" for node in config.network_nodes}
        self.repairs: list[dict[str, Any]] = []
        self.started_at: datetime | None = None

        # Counters exposed through GET /state (FR-NET-01).
        self.raw_bytes: int = 0
        self.cloud_bytes: int = 0  # informational only; the edge owns its own counter
        self.messages_sent: int = 0
        self.raw_samples: int = 0

        # Static catalogues.
        self._surges_by_tick = self._group_by_tick(self.generator.surges)
        self._strikes_by_tick = self._group_strikes()
        self._extra_surges_by_tick: dict[int, list[SurgeRecord]] = {}
        self._extra_strikes_by_tick: dict[int, list[StrikeRecord]] = {}

    # -- catalogues ----------------------------------------------------------

    def _tick_of(self, ts: datetime) -> int:
        index = self.generator.sample_index(ts)
        return max(index, 0)

    def _group_by_tick(self, surges: list[SurgeRecord]) -> dict[int, list[SurgeRecord]]:
        grouped: dict[int, list[SurgeRecord]] = {}
        for surge in surges:
            grouped.setdefault(self._tick_of(surge.ts), []).append(surge)
        return grouped

    def _group_strikes(self) -> dict[int, list[StrikeRecord]]:
        grouped: dict[int, list[StrikeRecord]] = {}
        for strike in self.generator.strikes:
            grouped.setdefault(self._tick_of(strike.ts), []).append(strike)
        return grouped

    # -- scenario control ----------------------------------------------------

    def start_scenario(self, name: str) -> ScenarioSpec:
        """Start a named scenario from the current simulated clock (FR-SIM-08)."""
        spec = load_scenario(name)
        now = self.clock.now
        self.scenario = spec
        self.started_at = now
        self.faults = []
        self.extra_surges = []
        self.hot_afternoon = None
        self.link_state = {node: "UP" for node in self.config.network_nodes}
        self._extra_surges_by_tick = {}
        self._extra_strikes_by_tick = {}

        anchor = scenario_anchor(spec, now)
        for fault in spec.faults:
            start = anchor + timedelta(hours=fault.start_offset_hours)
            window = FaultWindow(
                kind=fault.kind,
                asset_id=fault.asset_id,
                start=start,
                end=None,  # finite windows are bounded by duration_hours
                signal=fault.signal,
                duration_hours=fault.duration_hours,
                params=dict(fault.params),
                node_id=self.generator.assets[fault.asset_id].node_id
                if fault.asset_id in self.generator.assets
                else None,
            )
            self.faults.append(window)

        for index, surge in enumerate(spec.surges):
            start = anchor + timedelta(hours=surge.start_offset_hours)
            record = SurgeRecord(
                event_id=f"SRG-SCN-{surge.asset_id}-{start.strftime('%Y%m%dT%H%M')}",
                asset_id=surge.asset_id,
                ts=start,
                peak_v=float(surge.peak_v),
                rise_us=float(surge.rise_us),
                duration_us=float(surge.duration_us),
                energy_j=float(surge.energy_j),
                start_cmd=bool(surge.start_cmd),
                strike_id=None,
            )
            self.extra_surges.append(record)
            self._extra_surges_by_tick.setdefault(self._tick_of(start), []).append(record)
            if surge.strike and not surge.start_cmd:
                strike = self._scenario_strike(
                    index, surge.asset_id, start, surge.strike_distance_km
                )
                self._extra_strikes_by_tick.setdefault(self._tick_of(strike.ts), []).append(strike)

        for node, state in spec.link.items():
            self.link_state[node] = state

        if spec.hot_afternoon is not None:
            start_h, end_h, delta = spec.hot_afternoon
            # Relative to the start of the simulated run, so the warm wave covers
            # the same sample indices whatever the clock says (FR-SIM-06).
            self.hot_afternoon = (
                self.generator.start_ts + timedelta(hours=start_h),
                self.generator.start_ts + timedelta(hours=end_h),
                delta,
            )

        clock_speed = spec.clock.get("speed") if spec.clock else None
        if clock_speed:
            self.clock.set_speed(float(clock_speed))

        if self._record_ground_truth is not None:
            for truth in spec.ground_truth:
                self._record_ground_truth(
                    scenario_id=name,
                    asset_id=truth.asset_id,
                    true_cause=truth.true_cause,
                    fault_start=self._first_fault_start(truth.asset_id),
                    failure_date=truth.failure_date,
                    notes=truth.notes,
                )
        return spec

    def _first_fault_start(self, asset_id: str) -> datetime | None:
        starts = [w.start for w in self.faults if w.asset_id == asset_id]
        return min(starts) if starts else None

    def repair(self, asset_id: str) -> dict[str, Any]:
        """FR-SIM-10: remove the injected fault from data generated after ``now``."""
        now = self.clock.now
        repaired: list[str] = []
        for window in self.faults:
            if window.asset_id != asset_id or window.start >= now:
                continue
            if window.end is None or window.end > now:
                window.stop(now)
                repaired.append(window.kind)
        self.repairs.append({"asset_id": asset_id, "ts": now.isoformat(), "faults": repaired})
        return {"asset_id": asset_id, "repair_ts": now, "faults_removed": repaired}

    def _window_down(self, node_id: str, ts: datetime) -> bool:
        """A ``link_down`` fault window silences its node while it is active."""
        return any(
            w.kind == "link_down" and w.node_id == node_id and w.active(ts) for w in self.faults
        )

    def set_link(self, node_id: str, state: LinkValue) -> None:
        if node_id not in self.link_state:
            raise KeyError(node_id)
        if state not in {"UP", "DEGRADED", "DOWN"}:
            raise ValueError(state)
        self.link_state[node_id] = state

    def scenario_storms(self) -> list[tuple[datetime, datetime]]:
        """The active scenario's storm window, from its first to its last strike."""
        strikes = [strike for tick in self._extra_strikes_by_tick.values() for strike in tick]
        if not strikes:
            return []
        return [(min(s.ts for s in strikes), max(s.ts for s in strikes))]

    def _scenario_strike(
        self, index: int, asset_id: str, surge_ts: datetime, distance_km: float | None
    ) -> StrikeRecord:
        """The strike behind a scenario's lightning surge, just before it.

        Placed at a fixed bearing per surge so a replay is identical (FR-SIM-06).
        """
        distance = float(
            SIM_DEFAULTS["scenario_strike_distance_km"] if distance_km is None else distance_km
        )
        angle = (index * 2.399963) % (2 * math.pi)  # golden angle: spread, deterministic
        ts = surge_ts - timedelta(seconds=float(SIM_DEFAULTS["scenario_strike_lead_s"]))
        return StrikeRecord(
            strike_id=f"STK-SCN-{asset_id}-{surge_ts.strftime('%Y%m%dT%H%M%S')}",
            ts=ts,
            lat=round(float(SIM_DEFAULTS["building_lat"]) + distance * math.cos(angle) / 111.0, 5),
            lon=round(float(SIM_DEFAULTS["building_lon"]) + distance * math.sin(angle) / 111.0, 5),
            strength_ka=float(SIM_DEFAULTS["scenario_strike_strength_ka"]),
            distance_km=round(distance, 3),
        )

    def reset(self) -> None:
        self.scenario = None
        self.faults = []
        self.extra_surges = []
        self.hot_afternoon = None
        self.link_state = {node: "UP" for node in self.config.network_nodes}
        self._extra_surges_by_tick = {}
        self._extra_strikes_by_tick = {}
        self.repairs = []
        self.started_at = None
        self.clock.reset(start_ts=self.generator.start_ts)
        with self._backlog_lock:
            self._backlog.clear()
        self._last_tick = -1
        self.raw_bytes = 0
        self.cloud_bytes = 0
        self.messages_sent = 0
        self.raw_samples = 0

    # -- tick generation -----------------------------------------------------

    def _windows_for(self, asset_id: str) -> list[FaultWindow]:
        return [w for w in self.faults if w.asset_id == asset_id]

    def _node_down(self, node_id: str, ts: datetime) -> bool:
        """Manual DOWN from POST /link, or an active ``link_down`` fault window."""
        return self.link_state.get(node_id) == "DOWN" or self._window_down(node_id, ts)

    def _outdoor_at(self, index: int, ts: datetime) -> float:
        """Outdoor temperature for one sample, plus the hot-afternoon warm wave (AT-01)."""
        base = float(self.generator.outdoor_temp_c[index])
        if self.hot_afternoon is not None:
            start, end, delta = self.hot_afternoon
            if start <= ts < end:
                base += delta
        return base

    def _power_scale_for(self, asset_id: str, ts: datetime) -> float:
        """Hot-afternoon load: chiller and switchboard follow outdoor temperature (AT-01)."""
        if self.hot_afternoon is None:
            return 1.0
        start, end, delta = self.hot_afternoon
        if not (start <= ts < end):
            return 1.0
        asset = self.generator.assets[asset_id]
        if asset.kind == "chiller":
            return 1.0 + delta * 0.04
        if asset.kind == "switchboard":
            return 1.0 + delta * 0.02
        return 1.0

    def _prepared_signals(self, asset_id: str, index: int, ts: datetime) -> dict[str, Any]:
        """Base signals for one asset at one sample, with its graded faults applied.

        Each graded fault only ever rewrites the array named by ``window.signal``.
        """
        base = self.generator.readings[asset_id]
        ts_list = [ts]
        signals: dict[str, Any] = {
            "power_kw": float(base.power_kw[index]) * self._power_scale_for(asset_id, ts),
            "voltage_v": float(base.voltage_v[index]),
            "vibration_mm_s": float(base.vibration_mm_s[index]),
            "temp_c": float(base.temp_c[index]),
        }
        if self.generator.assets[asset_id].kind == "chiller":
            # Space temperature follows the outdoor warm wave, not the setpoint.
            signals["temp_c"] += (
                self._outdoor_at(index, ts)
                - float(base.temp_c[index])
                - SIM_DEFAULTS["indoor_rise_c"]
            )
            signals["temp_c"] = float(base.temp_c[index]) + (
                self._outdoor_at(index, ts) - self.generator.outdoor_temp_c[index]
            )
        for window in self._windows_for(asset_id):
            if window.kind not in GRADED_KINDS or window.signal not in signals:
                continue
            one = np.array([signals[window.signal]], dtype=float)
            signals[window.signal] = float(effect_on_base_series(window, one, ts_list)[0])
        return signals

    def _surge_sag(self, index: int, asset_id: str, ts: datetime) -> float:
        """A lightning surge inside this sample produces a small voltage dip."""
        start = ts - STRIKE_TICK_TS_FLOOR
        candidates = self._surges_by_tick.get(index, []) + self._extra_surges_by_tick.get(index, [])
        for surge in candidates:
            if surge.asset_id == asset_id and start <= surge.ts <= ts and not surge.start_cmd:
                return float(SIM_DEFAULTS["voltage_sag_v"])
        return 0.0

    def generate_tick(self, index: int) -> list[dict[str, Any]]:
        """Build every edge-facing message for one sample index.

        Returns a list of ``{"kind": str, "payload": dict}``. The payloads are
        extra-field-free dumps of the shared v1 schemas (EIR-08).
        """
        if index < 0 or index >= self.generator.n:
            return []
        ts = self.generator.timestamps[index]
        rng = sub_stream(self.config.seed * 1_000_003 + index, _tick_key(index))
        messages: list[dict[str, Any]] = []
        outdoor = self._outdoor_at(index, ts)
        occupancy = float(self.generator.occupancy[index])

        for node in self.config.network_nodes:
            down = self._node_down(node, ts)
            for asset_id in self.generator.node_assets.get(node, []):
                asset_down = down or any(
                    w.kind == "link_down" and w.active(ts) for w in self._windows_for(asset_id)
                )
                if asset_down:
                    continue  # FR-NET-06: all channels of the node go silent
                signals = self._prepared_signals(asset_id, index, ts)
                voltage = signals["voltage_v"] - self._surge_sag(index, asset_id, ts)
                power = signals["power_kw"]
                reading = {
                    "asset_id": asset_id,
                    "node_id": node,
                    "ts": ts,
                    "source_ts": ts,
                    "power_kw": round(power, 3),
                    "voltage_v": round(voltage, 2),
                    "current_a": self.generator.current_a(power, voltage),
                    "vibration_mm_s": round(signals["vibration_mm_s"], 3)
                    if self.generator.assets[asset_id].kind != "switchboard"
                    else None,
                    "temp_c": round(signals["temp_c"], 2),
                    "outdoor_temp_c": round(outdoor, 2),
                    "occupancy": round(occupancy, 3),
                    "startup_flag": bool(self.generator.readings[asset_id].startup[index]),
                }
                reading = apply_to_reading(reading, ts, self._windows_for(asset_id))
                model = RawReading(**reading)
                messages.append({"kind": "RawReading", "payload": model.model_dump(mode="json")})

            # FR-SIM-06/FR-NET-04: one heartbeat per node every sample, down or not.
            signal, latency, loss = self._link_sample(node, rng)
            state = self.link_state.get(node, "UP")
            if down:
                state = "DOWN"
            if state == "DEGRADED":
                signal = float(SIM_DEFAULTS["link_degraded_signal_dbm"]) + float(rng.normal(0, 1.0))
                latency = float(SIM_DEFAULTS["link_degraded_latency_ms"]) + float(
                    rng.normal(0, 6.0)
                )
                loss = float(SIM_DEFAULTS["link_degraded_loss_pct"]) + float(rng.normal(0, 0.8))
            elif state == "DOWN":
                signal = float(SIM_DEFAULTS["link_down_signal_dbm"]) + float(rng.normal(0, 0.7))
                latency = 0.0
                loss = 100.0
            heartbeat = NodeHeartbeat(
                node_id=node,
                ts=ts,
                signal_dbm=round(signal, 2),
                latency_ms=round(max(latency, 0.0), 1),
                loss_pct=round(min(max(loss, 0.0), 100.0), 2),
                state=state,  # type: ignore[arg-type]
                simulated=True,
            )
            messages.append({"kind": "NodeHeartbeat", "payload": heartbeat.model_dump(mode="json")})

        for strike in self._strikes_by_tick.get(index, []) + self._extra_strikes_by_tick.get(
            index, []
        ):
            messages.append(
                {
                    "kind": "Strike",
                    "payload": Strike(
                        strike_id=strike.strike_id,
                        ts=strike.ts,
                        lat=strike.lat,
                        lon=strike.lon,
                        strength_ka=strike.strength_ka,
                        distance_km=strike.distance_km,
                    ).model_dump(mode="json"),
                }
            )

        surges = list(self._surges_by_tick.get(index, [])) + list(
            self._extra_surges_by_tick.get(index, [])
        )
        for surge in sorted(surges, key=lambda s: s.ts):
            if self._node_down(self.generator.assets[surge.asset_id].node_id, ts):
                continue
            messages.append(
                {
                    "kind": "RawSurgeEvent",
                    "payload": RawSurgeEvent(
                        event_id=surge.event_id,
                        asset_id=surge.asset_id,
                        ts=surge.ts,
                        peak_v=surge.peak_v,
                        rise_us=surge.rise_us,
                        duration_us=surge.duration_us,
                        energy_j=surge.energy_j,
                        start_cmd=surge.start_cmd,
                    ).model_dump(mode="json"),
                }
            )

        return messages

    def _link_sample(self, node: str, rng: np.random.Generator) -> tuple[float, float, float]:
        signal = self.generator.link_signal[node] + float(rng.normal(0.0, 0.35))
        latency = self.generator.link_latency[node] + float(rng.normal(0.0, 1.2))
        loss = self.generator.link_loss[node] + float(rng.normal(0.0, 0.08))
        return signal, max(latency, 1.0), max(loss, 0.0)

    def _count_bytes(self, messages: list[dict[str, Any]]) -> None:
        """Raw-bytes counter (FR-NET-01, EIR-08).

        Counts what a gateway streaming *raw samples* would have put on the wire:
        every field of every RawReading at full precision, plus surge and strike
        records, serialised as compact JSON. Heartbeats are network plumbing and
        not part of the raw sample stream, so they are excluded.

        Pure accounting on purpose: ``generate_tick`` stays side-effect free, so
        replaying a tick for tests never inflates the counter. ``advance_to`` is
        the only caller that advances it.
        """
        for message in messages:
            if message["kind"] == "NodeHeartbeat":
                continue
            size = len(json.dumps(message["payload"], separators=(",", ":")))
            if message["kind"] == "RawReading":
                # One generated reading stands for every raw sample a meter
                # would have streamed in the interval (raw_sample_period_s).
                samples = self.config.raw_samples_per_reading
                self.raw_bytes += size * samples
                self.raw_samples += samples
            else:
                self.raw_bytes += size
        self.messages_sent += len(messages)

    # -- scheduler -----------------------------------------------------------

    @property
    def last_tick(self) -> int:
        return self._last_tick

    def tick_within_range(self, index: int) -> int | None:
        """Return ``index`` if it still falls inside the configured run, else ``None``."""
        return index if 0 <= index < self.generator.n else None

    def advance_to(self, now: datetime) -> list[tuple[int, list[dict[str, Any]]]]:
        """Generate every tick whose sample time has been passed, in order.

        Ticks that fall outside the configured simulation window are skipped so
        a fast-forward past the end does not fabricate data.
        """
        produced: list[tuple[int, list[dict[str, Any]]]] = []
        index = self.generator.sample_index(now)
        upper = min(index, self.generator.n - 1)
        while self._last_tick < upper:
            self._last_tick += 1
            messages = self.generate_tick(self._last_tick)
            self._count_bytes(messages)
            with self._backlog_lock:
                self._backlog.extend((self._last_tick, message) for message in messages)
            produced.append((self._last_tick, messages))
        return produced

    def pending(self, since_tick: int) -> list[dict[str, Any]]:
        """Backlog for a client that is catching up (FR-SIM-07 pause/play)."""
        return [message for _, message in self.pending_ticks(since_tick)]

    def pending_ticks(self, since_tick: int) -> list[tuple[int, dict[str, Any]]]:
        """Like ``pending`` but with each message's tick, read from one snapshot.

        A client must move its cursor to the last tick it actually sent, not to
        ``buffered_tick`` read later: ticks added in between would be skipped.
        """
        with self._backlog_lock:
            snapshot = list(self._backlog)
        return [(index, message) for index, message in snapshot if index > since_tick]

    @property
    def buffered_tick(self) -> int:
        """Latest tick index present in the backlog (``-1`` when empty)."""
        with self._backlog_lock:
            return self._backlog[-1][0] if self._backlog else -1

    # -- state ---------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        clock = self.clock.snapshot()
        window = self.config.days * 24
        elapsed = (self.clock.now - self.generator.start_ts).total_seconds() / 3600.0
        return {
            "clock": {
                **clock,
                "day": round(elapsed / 24.0, 2),
                "of_days": self.config.days,
                "progress_pct": round(min(max(elapsed / window, 0.0), 1.0) * 100.0, 1),
            },
            "scenario": {
                "active": self.scenario is not None,
                # The scenario name is control-panel information, never sent on /stream.
                "name": self.scenario.name if self.scenario else None,
                "covers": list(self.scenario.covers) if self.scenario else [],
                "started_at": self.started_at.isoformat() if self.started_at else None,
            },
            "links": {
                node: {
                    "state": "DOWN"
                    if self._node_down(node, self.clock.now)
                    else self.link_state.get(node, "UP"),
                    "simulated": True,
                }
                for node in self.config.network_nodes
            },
            "raw_bytes": self.raw_bytes,
            "raw_samples": self.raw_samples,
            "messages_sent": self.messages_sent,
            "repairs": list(self.repairs),
            "last_tick": self._last_tick,
            "config": {
                "seed": self.config.seed,
                "days": self.config.days,
                "interval_minutes": self.config.interval_minutes,
                "training_days": self.config.training_days,
                "power_factor": self.config.power_factor,
            },
        }


__all__ = ["LinkValue", "SimEngine"]
