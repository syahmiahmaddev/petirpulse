"""AT-04 and 5G/Edge network tests (FR-NET-01..08, FR-SD-08)."""

from __future__ import annotations

from datetime import UTC, datetime

from shared.schemas.messages_v1 import ByteCounter, LinkStatus
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.api.network import link_status
from backend.app.config import AppConfig
from backend.app.db import Base
from backend.app.events import EventHub
from backend.app.models import Asset, Issue, Ticket
from backend.app.services.ingest import IngestService
from backend.edge.counters import ByteCounters


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_at04_link_down_creates_connectivity_ticket_and_no_machine_issue() -> None:
    """AT-04: whole-node link-down raises a CONNECTIVITY ticket and zero machine issues."""
    session = _session()
    cfg = AppConfig()
    session.add(Asset(id="CH-1", name="Chiller 1", type="chiller", rated_kw=350.0, criticality=0.9))
    session.commit()

    ingest = IngestService(session, cfg, hub=EventHub())
    ingest.handle(
        "link_status",
        LinkStatus(
            node_id="node-ch1",
            state="DOWN",
            signal_dbm=-120.0,
            latency_ms=0.0,
            loss_pct=100.0,
            simulated=True,
        ),
    )

    tickets = list(session.scalars(select(Ticket)).all())
    issues = list(session.scalars(select(Issue)).all())
    assert len(tickets) == 1
    assert tickets[0].kind == "CONNECTIVITY"
    assert len(issues) == 0

    # Verify /api/link-status labels everything simulated and surfaces the ticket
    ingest.handle(
        "byte_counter",
        ByteCounter(
            ts=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
            raw_bytes=200_000,
            summary_bytes=12_000,
            lane="MACHINE",
        ),
    )
    payload = link_status(session=session, cfg=cfg)
    assert payload["nodes"][0]["node_id"] == "node-ch1"
    assert payload["nodes"][0]["state"] == "DOWN"
    assert payload["nodes"][0]["simulated"] is True
    assert payload["bytes"]["reduction_pct"] == 94.0
    assert payload["bytes"]["simulated"] is True
    assert payload["lanes"]["MACHINE"]["simulated"] is True
    assert payload["lanes"]["TENANT"]["simulated"] is True
    assert len(payload["connectivity_tickets"]) == 1


def test_edge_byte_counters_reduction_calculation() -> None:
    counters = ByteCounters(raw_bytes=10_000)
    counters.count("reading_summary", {"asset_id": "CH-1", "power": 210.5})
    pct = counters.reduction_pct()
    assert pct is not None
    assert pct > 90.0
