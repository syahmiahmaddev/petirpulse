"""Edge pipeline: sensor stream in, edge messages out (TDD 4.2 to 4.4, EIR-05).

One object wires the detectors together in the order the design requires:

1. :class:`SensorDoctorTracker` checks every reading first (AI_CODING_RULES rule 4).
2. :class:`ChillerSenseTracker` scores trusted, non-startup readings for drift.
3. :class:`classify_surge` and :class:`DoseLedger` classify surges and add dose.
4. :class:`StormTracker` closes storms for the post-storm summary.

The engine has no network or clock of its own. It takes simulator messages and
returns ``(message_type, payload)`` pairs for the core API, so the whole edge
decision path is testable without a socket (TR-QA-01). Nothing here imports
``backend.app.trial`` or any LLM (TR-AI-01, TR-AI-04).
"""

from __future__ import annotations

import json
import logging
from collections import deque
from dataclasses import replace
from datetime import datetime
from typing import Any

from shared.schemas.messages_v1 import (
    DoseUpdate,
    LinkStatus,
    NodeHeartbeat,
    RawReading,
    RawSurgeEvent,
    ReadingSummary,
    Strike,
    SurgeEventRecord,
    unwrap_frame,
)

from backend.app.config import AppConfig
from backend.edge.baseline import ChillerSenseTracker
from backend.edge.counters import ByteCounters
from backend.edge.dose import DoseLedger, DoseTotals, new_ledger, spd_consumed_pct
from backend.edge.sensor_doctor import ReadingCheck, SensorDoctorTracker
from backend.edge.storm_tracker import StormTracker
from backend.edge.surge import classify_surge

EdgeMessage = tuple[str, dict[str, Any]]
RECENT_STRIKES = 64
logger = logging.getLogger("petirpulse.edge")


class EdgeEngine:
    """Stateful edge pipeline. Feed ``handle`` with simulator messages in order."""

    def __init__(self, cfg: AppConfig, ledger: DoseLedger | None = None) -> None:
        self.cfg = cfg
        self.doctor = SensorDoctorTracker(cfg=cfg)
        self.chillers: dict[str, ChillerSenseTracker] = {}
        self.ledger = ledger if ledger is not None else new_ledger(cfg)
        self.storm = StormTracker(cfg=cfg)
        self.storm_summaries: list[dict[str, Any]] = []
        self.counters = ByteCounters()
        self._strikes: deque[Strike] = deque(maxlen=RECENT_STRIKES)
        self._link: dict[str, NodeHeartbeat] = {}
        self._last_counter_ts: datetime | None = None

    # -- setup ---------------------------------------------------------------

    def seed_dose(self, asset_doses: dict[str, float], spd_doses: dict[str, float]) -> None:
        """Start from the dose the core already holds (FR-SG-04: survives restarts).

        The core persists every ``DoseUpdate``; a restarted edge that began at zero
        would report a shrinking dose.
        """
        spd_ids = {asset.spd for asset in self.cfg.assets.values() if asset.spd is not None} | {
            key for key, value in self.cfg.assets.items() if value.type == "spd"
        }
        asset_totals = {
            asset_id: DoseTotals(dose_asset=float(dose))
            for asset_id, dose in asset_doses.items()
            if asset_id not in spd_ids
        }
        spd_totals = {
            spd_id: DoseTotals(dose_spd=float(dose)) for spd_id, dose in spd_doses.items()
        }
        self.ledger = replace(self.ledger, asset_totals=asset_totals, spd_totals=spd_totals)

    def _chiller(self, asset_id: str) -> ChillerSenseTracker:
        """Per-asset ChillerSense tracker, created on first sight of the asset."""
        if asset_id not in self.chillers:
            asset = self.cfg.assets.get(asset_id)
            rated = float(asset.rated_kw) if asset is not None and asset.rated_kw else 0.0
            self.chillers[asset_id] = ChillerSenseTracker(cfg=self.cfg, rated_kw=rated)
        return self.chillers[asset_id]

    # -- inputs --------------------------------------------------------------

    def handle(self, message: dict[str, Any]) -> list[EdgeMessage]:
        """Process one v1 stream frame (``{"v": 1, "type", "data"}``); return edge messages.

        The frame is the documented wire format (TR-ARC-03, TR-INT-03), the same
        one a real sensor gateway would send. A message type this edge does not
        know is ignored, not rejected: an older edge must keep working when the
        gateway learns a new type (EIR-08).
        """
        kind, payload = unwrap_frame(message)
        if kind == "RawReading":
            return self._on_reading(RawReading(**payload))
        if kind == "RawSurgeEvent":
            return self._on_surge(RawSurgeEvent(**payload))
        if kind == "Strike":
            strike = Strike(**payload)
            self._strikes.append(strike)
            self.storm.feed_strike(strike)
            # Forwarded as an event record (FR-NET-02 allows events): the core's
            # post-storm triage and strike map read strikes from its own store
            # (FR-SG-09, FR-STM-03), and nothing else would put them there.
            return [("strike", strike.model_dump(mode="json"))]
        if kind == "NodeHeartbeat":
            return self._on_heartbeat(NodeHeartbeat(**payload))
        return []

    def tick(self, now: datetime) -> list[EdgeMessage]:
        """Report byte counters once per simulator sample instant."""
        self._close_storm(now)
        if self._last_counter_ts is None or now > self._last_counter_ts:
            self._last_counter_ts = now
            return [("byte_counter", self.counters.message(now).model_dump(mode="json"))]
        return []

    def _close_storm(self, now: datetime) -> None:
        """FR-SG-07 / FR-SG-09: when a storm has been quiet long enough, emit its summary.

        The v1 message schema has no post-storm message yet, so the summary is
        logged and kept for the edge ``/state`` diagnostics, like candidates
        were before the core endpoints existed.
        """
        finished = self.storm.tick(now)
        if finished is None:
            return
        record = {
            "storm_id": finished.storm_id,
            "started_at": finished.started_at.isoformat(),
            "ended_at": finished.ended_at.isoformat(),
            "strike_count": finished.strike_count,
            "surge_count": finished.surge_count,
            "dose_by_asset": {k: round(v, 6) for k, v in finished.ranked_assets()},
            "total_dose": round(finished.total_dose, 6),
            "dose_model": "modelling assumption, not a validated surge-wear law",
        }
        self.storm_summaries.append(record)
        logger.info("storm ended; post-storm summary %s", json.dumps(record))

    # -- readings ------------------------------------------------------------

    def _on_reading(self, reading: RawReading) -> list[EdgeMessage]:
        out: list[EdgeMessage] = self.tick(reading.ts)
        check = self.doctor.feed(reading)
        out.extend(self._sensor_messages(check))

        power_trusted = reading.power_kw is not None and check.is_trusted("power_kw")
        result = self._chiller(reading.asset_id).feed(
            reading, power_trusted, check.is_trusted("vibration_mm_s")
        )
        if reading.power_kw is None:
            # No power means no summary (a zero would be an invented reading),
            # but a vibration candidate from the same reading still goes up.
            for candidate in result.candidates:
                out.append(("anomaly_candidate", candidate.model_dump(mode="json")))
            return out
        summary = ReadingSummary(
            asset_id=reading.asset_id,
            ts=reading.ts,
            source_ts=reading.source_ts,
            power=reading.power_kw,
            expected=result.expected,
            residual=result.residual,
            startup_flag=reading.startup_flag,
            trust=check.trust,
        )
        out.append(("reading_summary", summary.model_dump(mode="json")))
        for candidate in result.candidates:
            out.append(("anomaly_candidate", candidate.model_dump(mode="json")))
        return out

    def _sensor_messages(self, check: ReadingCheck) -> list[EdgeMessage]:
        out: list[EdgeMessage] = []
        for status in check.statuses:
            out.append(("sensor_status", status.model_dump(mode="json")))
        return out

    # -- surges and dose -----------------------------------------------------

    def _on_surge(self, event: RawSurgeEvent) -> list[EdgeMessage]:
        out: list[EdgeMessage] = []
        classification = classify_surge(event, list(self._strikes), self.cfg)
        # FR-SD-06: a reading the doctor does not trust cannot add dose either.
        if self.doctor.channel_trust(event.asset_id, "power_kw") == "UNTRUSTED":
            applied = self.ledger
            increment = 0.0
        else:
            applied, increment = self.ledger.apply(event, classification)
        self.ledger = applied
        self.storm.feed_surge(event, classification, event.ts)
        record = SurgeEventRecord(
            event_id=event.event_id,
            asset_id=event.asset_id,
            ts=event.ts,
            peak_v=event.peak_v,
            rise_us=event.rise_us,
            duration_us=event.duration_us,
            energy_j=event.energy_j,
            start_cmd=event.start_cmd,
            surge_class=classification.cls,
            dose_increment=increment,
        )
        # ``class`` is the field name on the wire (v1 schema alias).
        out.append(("surge_event", record.model_dump(mode="json", by_alias=True)))
        if increment > 0.0:
            out.append(self._asset_dose(event.asset_id))
            spd_id = self._spd_for(event.asset_id)
            if spd_id is not None:
                out.append(self._spd_dose(spd_id))
        return out

    def _spd_for(self, asset_id: str) -> str | None:
        asset = self.cfg.assets.get(asset_id)
        return asset.spd if asset is not None else None

    def _asset_dose(self, asset_id: str) -> EdgeMessage:
        update = self.ledger.update_for(asset_id)
        return ("dose_update", update.model_dump(mode="json"))

    def _spd_dose(self, spd_id: str) -> EdgeMessage:
        dose = self.ledger.spd_dose(spd_id)
        consumed = spd_consumed_pct(dose, spd_id, self.cfg)
        update = DoseUpdate(asset_id=spd_id, dose=dose, spd_consumed_pct=consumed)
        return ("dose_update", update.model_dump(mode="json"))

    # -- link ----------------------------------------------------------------

    def _on_heartbeat(self, heartbeat: NodeHeartbeat) -> list[EdgeMessage]:
        out: list[EdgeMessage] = self.tick(heartbeat.ts)
        self._link[heartbeat.node_id] = heartbeat
        out.append(("link_status", self._link_status(heartbeat).model_dump(mode="json")))

        # FR-SD-08: a node whose readings stopped is a link problem. The heartbeat
        # may still arrive, so silence is judged from the readings themselves.
        interval = float(self.cfg.simulation.interval_minutes)
        for node_id in self.doctor.silent_nodes(heartbeat.ts, interval):
            latest = self._link.get(node_id, heartbeat)
            if latest.state != "DOWN":
                out.append(
                    (
                        "link_status",
                        LinkStatus(
                            node_id=node_id,
                            state="DOWN",
                            signal_dbm=latest.signal_dbm,
                            latency_ms=latest.latency_ms,
                            loss_pct=latest.loss_pct,
                            simulated=latest.simulated,
                        ).model_dump(mode="json"),
                    )
                )
        return out

    def _link_status(self, heartbeat: NodeHeartbeat) -> LinkStatus:
        return LinkStatus(
            node_id=heartbeat.node_id,
            state=heartbeat.state,
            signal_dbm=heartbeat.signal_dbm,
            latency_ms=heartbeat.latency_ms,
            loss_pct=heartbeat.loss_pct,
            simulated=heartbeat.simulated,
        )


__all__ = ["EdgeEngine", "EdgeMessage"]
