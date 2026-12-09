"""Ingest: edge messages in, stored state and side effects out (EIR-05, EIR-07).

One endpoint, ``POST /internal/edge/{message_type}``, receives every message
type of ``shared/schemas/messages_v1`` that the edge sends. Each message is
validated against its schema by the router, then persisted here and fanned out
to the WebSocket channels after the commit, so subscribers never see data that
was rolled back.

Side effects, each with its own rule:

* an ``anomaly_candidate`` becomes a ranked issue (FR-RK-01..05);
* a ``sensor_status`` below ``TRUSTED`` opens a sensor ticket and a return to
  ``TRUSTED`` closes it. Sensor problems become tickets, never machine issues
  (FR-SD-07);
* a ``reading_summary`` re-checks recovery for the asset's fixed work orders
  (FR-WO-04).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from shared.schemas.messages_v1 import (
    AnomalyCandidate,
    ByteCounter,
    DoseUpdate,
    LinkStatus,
    ReadingSummary,
    SensorStatus,
    Strike,
    SurgeEventRecord,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.errors import ApiError
from backend.app.events import HUB, ISSUES, NETWORK, STREAM, EventHub
from backend.app.models import Ticket, utcnow
from backend.app.repositories import ops
from backend.app.services.issues import ingest_candidate, latest_trials
from backend.app.services.issues import summary as issue_summary
from backend.app.services.work_orders import WorkOrderService

# message type -> schema. ``strike`` is forwarded by the edge because post-storm
# triage in the core needs the strike record (FR-SG-09).
MESSAGE_MODELS: dict[str, type[BaseModel]] = {
    "reading_summary": ReadingSummary,
    "surge_event": SurgeEventRecord,
    "dose_update": DoseUpdate,
    "anomaly_candidate": AnomalyCandidate,
    "sensor_status": SensorStatus,
    "link_status": LinkStatus,
    "byte_counter": ByteCounter,
    "strike": Strike,
}


class IngestService:
    """Handles one validated edge message at a time with one session."""

    def __init__(self, session: Session, cfg: AppConfig, hub: EventHub | None = None) -> None:
        self.session = session
        self.cfg = cfg
        self.hub = hub if hub is not None else HUB
        self._events: list[tuple[str, str, dict[str, Any]]] = []

    def handle(self, message_type: str, message: BaseModel) -> dict[str, Any]:
        """Persist one message and run its side effects; returns what happened."""
        handler = getattr(self, f"_on_{message_type}", None)
        if handler is None:
            raise ApiError(
                404, "unknown_message_type", f"unknown edge message type {message_type!r}"
            )
        self._events = []
        result = handler(message)
        self.session.commit()
        # Only after the commit do subscribers hear about it.
        for channel, event_type, data in self._events:
            self.hub.publish(channel, event_type, data)
        return result

    def _queue(self, channel: str, event_type: str, data: dict[str, Any]) -> None:
        self._events.append((channel, event_type, data))

    def _require_asset(self, asset_id: str) -> None:
        if ops.ensure_asset(self.session, asset_id, self.cfg) is None:
            raise ApiError(422, "unknown_asset", f"asset {asset_id!r} is not configured")

    # -- handlers ------------------------------------------------------------

    def _on_reading_summary(self, message: ReadingSummary) -> dict[str, Any]:
        self._require_asset(message.asset_id)
        ops.insert_summary(self.session, message)
        data = message.model_dump(mode="json")
        self._queue(STREAM, "reading_summary", data)
        closed = WorkOrderService(self.session, self.cfg, self.hub).check_recoveries(
            message.asset_id
        )
        return {"stored": True, "work_orders_closed": closed}

    def _on_surge_event(self, message: SurgeEventRecord) -> dict[str, Any]:
        self._require_asset(message.asset_id)
        row = ops.insert_surge(self.session, message)
        if row is not None:
            self._queue(STREAM, "surge_event", message.model_dump(mode="json", by_alias=True))
        return {"stored": row is not None, "duplicate": row is None}

    def _on_dose_update(self, message: DoseUpdate) -> dict[str, Any]:
        self._require_asset(message.asset_id)
        ops.upsert_dose(self.session, message)
        self._queue(STREAM, "dose_update", message.model_dump(mode="json"))
        return {"stored": True}

    def _on_anomaly_candidate(self, message: AnomalyCandidate) -> dict[str, Any]:
        issue, created = ingest_candidate(self.session, message, self.cfg)
        trial = latest_trials(self.session, [issue.id]).get(issue.id)
        self._queue(
            ISSUES,
            "issue_created" if created else "issue_updated",
            issue_summary(issue, trial=trial),
        )
        return {"issue_id": issue.id, "created": created, "status": issue.status}

    def _on_sensor_status(self, message: SensorStatus) -> dict[str, Any]:
        asset_id = message.sensor_id.partition(":")[0]
        sensor = ops.upsert_sensor(self.session, message, self.cfg)
        if sensor is None:
            raise ApiError(422, "unknown_asset", f"asset {asset_id!r} is not configured")
        ticket_id: int | None = None
        if message.trust == "TRUSTED":
            ops.close_tickets(self.session, message.sensor_id)
        else:
            ticket, _created = ops.open_ticket(
                self.session, message.sensor_id, asset_id, "; ".join(message.reasons)
            )
            ticket_id = ticket.id
        self._queue(STREAM, "sensor_status", message.model_dump(mode="json"))
        return {"sensor_id": message.sensor_id, "trust": message.trust, "ticket_id": ticket_id}

    def _on_link_status(self, message: LinkStatus) -> dict[str, Any]:
        ops.insert_link(self.session, message)
        # AT-04 / FR-NET-06: whole-node link-down opens a CONNECTIVITY ticket, never a machine issue.
        asset_id = self._node_to_asset_id(message.node_id)
        ticket_id: int | None = None
        if asset_id is not None:
            open_ticket = self.session.scalars(
                select(Ticket)
                .where(
                    Ticket.asset_id == asset_id,
                    Ticket.kind == "CONNECTIVITY",
                    Ticket.status == "OPEN",
                )
                .limit(1)
            ).first()
            if message.state == "DOWN":
                if open_ticket is None:
                    ticket = Ticket(
                        asset_id=asset_id,
                        sensor_id=None,
                        kind="CONNECTIVITY",
                        reason=f"Node {message.node_id} link DOWN: Connection lost, not a machine fault",
                        status="OPEN",
                    )
                    self.session.add(ticket)
                    self.session.flush()
                    ticket_id = ticket.id
                else:
                    ticket_id = open_ticket.id
            elif message.state == "UP" and open_ticket is not None:
                open_ticket.status = "CLOSED"
                open_ticket.closed_at = utcnow()
        self._queue(NETWORK, "link_status", message.model_dump(mode="json"))
        return {"stored": True, "ticket_id": ticket_id}

    def _node_to_asset_id(self, node_id: str) -> str | None:
        normalized = node_id.removeprefix("node-").replace("-", "").lower()
        for asset_id in self.cfg.assets:
            if asset_id.replace("-", "").lower() == normalized:
                ops.ensure_asset(self.session, asset_id, self.cfg)
                return asset_id
        from backend.app.models import Asset

        for asset_id in self.session.scalars(select(Asset.id)):
            if asset_id.replace("-", "").lower() == normalized:
                return asset_id
        return None

    def _on_byte_counter(self, message: ByteCounter) -> dict[str, Any]:
        ops.insert_bytes(self.session, message)
        self._queue(NETWORK, "byte_counter", message.model_dump(mode="json"))
        return {"stored": True}

    def _on_strike(self, message: Strike) -> dict[str, Any]:
        ops.insert_strike(self.session, message)
        return {"stored": True}


__all__ = ["MESSAGE_MODELS", "IngestService"]
