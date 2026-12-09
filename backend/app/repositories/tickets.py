"""Ticket repository (TR-DAT-05, FR-TR-11).

SENSOR_FAULT and LINK_DOWN verdicts open a ticket instead of a work order.
Creation is idempotent: a re-run trial reuses the open ticket with the same
asset, kind and sensor.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Ticket

SENSOR_TICKET = "SENSOR"
CONNECTIVITY_TICKET = "CONNECTIVITY"


class TicketRepository:
    """Idempotent ticket creation."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def open_ticket(
        self,
        asset_id: str,
        kind: str,
        sensor_id: str | None = None,
    ) -> Ticket | None:
        stmt = (
            select(Ticket)
            .where(
                Ticket.asset_id == asset_id,
                Ticket.kind == kind,
                Ticket.status == "OPEN",
            )
            .order_by(Ticket.id.asc())
            .limit(1)
        )
        if sensor_id is None:
            stmt = stmt.where(Ticket.sensor_id.is_(None))
        else:
            stmt = stmt.where(Ticket.sensor_id == sensor_id)
        return self.session.scalars(stmt).first()

    def ensure_open(
        self,
        *,
        asset_id: str,
        kind: str,
        reason: str,
        sensor_id: str | None = None,
    ) -> Ticket:
        """Return the existing open ticket, or create one."""
        existing = self.open_ticket(asset_id, kind, sensor_id)
        if existing is not None:
            return existing
        ticket = Ticket(asset_id=asset_id, kind=kind, reason=reason, sensor_id=sensor_id)
        self.session.add(ticket)
        self.session.commit()
        self.session.refresh(ticket)
        return ticket
