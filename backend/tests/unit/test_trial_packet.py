"""Evidence packet tests (TDD 5.1, FR-TR-02, FR-TR-13, TR-SEC-08)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import load_config
from backend.app.db import Base
from backend.app.models import (
    Asset,
    DoseState,
    Issue,
    ReadingSummaryModel,
    Sensor,
    SurgeEventModel,
    Trial,
    WorkOrder,
)
from backend.app.trial.packet import build_packet

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture()
def session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as db:
        yield db


@pytest.fixture()
def issue(session: Session) -> Issue:
    session.add(
        Asset(
            id="CH-1",
            name="Chiller 1",
            type="chiller",
            criticality=0.9,
            age_years=12,
            rated_kw=350,
            spd_id="SPD-1",
        )
    )
    session.add(
        Sensor(
            id="S-CH-1-POWER",
            asset_id="CH-1",
            type="power_kw",
            node_id="node-ch1",
            min=0,
            max=500,
            trust="SUSPECT",
            trust_reasons=["single channel gap"],
        )
    )
    for index, residual in enumerate([1.0, 2.0, 3.0]):
        ts = NOW - timedelta(hours=3 - index)
        session.add(
            ReadingSummaryModel(
                asset_id="CH-1",
                ts=ts,
                source_ts=ts,
                power=300.0 + residual,
                expected=300.0,
                residual=residual,
                startup_flag=index == 0,
            )
        )
    session.add(
        SurgeEventModel(
            asset_id="CH-1",
            ts=NOW - timedelta(days=2),
            peak_v=3600.0,
            rise_us=4.0,
            duration_us=85.0,
            energy_j=460.0,
            start_cmd=False,
            surge_class="LIGHTNING_SURGE",
            dose_increment=2.5,
        )
    )
    session.add(DoseState(asset_id="CH-1", dose=2.5, spd_consumed_pct=42.0, updated_at=NOW))
    record = Issue(
        asset_id="CH-1",
        kind="DRIFT",
        failure_risk=0.8,
        tenant_impact=0.9,
        energy_waste=0.4,
        score=0.75,
        excess_kw=28.0,
        time_left_low=10,
        time_left_high=40,
        created_at=NOW,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    session.add(WorkOrder(issue_id=record.id, state="FIXED", created_at=NOW - timedelta(days=10)))
    session.add(
        Trial(
            issue_id=record.id,
            disposition="WORK_ORDER",
            verdict_json={"cause": "LIGHTNING_DAMAGE", "confidence": 0.8},
        )
    )
    session.commit()
    return record


def test_packet_sections_and_sequential_ids(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    assert [item.section for item in packet.items] == [
        "issue",
        "asset",
        "window",
        "residuals",
        "surge",
        "sensor_health",
        "context",
        "history",
        "inspections",
        "references",
        "coverage",
    ]
    assert [item.id for item in packet.items] == [f"E{i}" for i in range(1, 12)]
    assert packet.item_ids() == {f"E{i}" for i in range(1, 12)}


def test_every_item_names_its_source(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    sources = {item.section: item.source for item in packet.items}
    assert sources["inspections"] == "technician_reported"
    assert sources["residuals"] == "sensor_automatic"
    assert sources["sensor_health"] == "sensor_doctor"
    assert all(item.source for item in packet.items)


def test_coverage_lists_what_is_missing(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    coverage = next(item for item in packet.items if item.section == "coverage").data
    assert set(coverage) >= {"sufficient", "available", "missing", "assumptions"}
    assert "No technician inspection on record for this asset" in coverage["missing"]


def test_packet_copies_time_left_and_window(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    assert packet.time_left_days == (10, 40)
    assert packet.window_end == NOW
    assert packet.window_start == NOW - timedelta(days=14)


def test_packet_contains_operational_evidence_only(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    dumped = json.dumps(packet.as_json()).lower()
    for forbidden in ("ground_truth", "true_cause", "scenario", "tenant"):
        assert forbidden not in dumped
    references = next(item for item in packet.items if item.section == "references")
    assert references.data["cases"] == []

    residuals = next(item for item in packet.items if item.section == "residuals")
    assert residuals.data["summary"]["mean"] == 2.0
    assert residuals.data["daily"][0]["readings"] == 3


def test_packet_reports_sensor_trust_and_history(session: Session, issue: Issue) -> None:
    packet = build_packet(issue, session, load_config(), now=NOW)
    sensors = next(item for item in packet.items if item.section == "sensor_health")
    assert sensors.data["sensors"][0]["trust"] == "SUSPECT"
    history = next(item for item in packet.items if item.section == "history")
    assert history.data["work_orders"][0]["state"] == "FIXED"
    assert history.data["earlier_trials"][0]["cause"] == "LIGHTNING_DAMAGE"


def test_packet_rejects_unknown_asset(session: Session) -> None:
    orphan = Issue(id=uuid.uuid4().int % 1_000_000, asset_id="NOPE", kind="DRIFT")
    session.add(orphan)
    session.commit()
    with pytest.raises(ValueError, match="does not exist"):
        build_packet(orphan, session, load_config(), now=NOW)
