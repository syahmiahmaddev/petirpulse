"""Unit & AT-10 tests for the sustainability ledger (FR-SUS-01..08, TR-SUS-01..04)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import AppConfig, LedgerConfig
from backend.app.db import Base
from backend.app.events import EventHub
from backend.app.ledger import (
    build_ledger_summary,
    compute_co2e_avoided_kg,
    compute_energy_saved_kwh,
    compute_lead_time_gained_days,
)
from backend.app.models import (
    Asset,
    ByteCounterModel,
    Feedback,
    Issue,
    ReadingSummaryModel,
    Trial,
)
from backend.app.services.work_orders import WorkOrderService
from backend.app.work_orders import CLOSED, FIXED


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_ledger_formulas_fixed_inputs() -> None:
    # FR-SUS-01: energy saved = excess * unrepaired - excess * early
    assert compute_energy_saved_kwh(20.0, 240.0, 24.0) == 4320.0
    assert compute_energy_saved_kwh(0.0, 240.0, 24.0) == 0.0
    # FR-SUS-02 / TR-SUS-03: null emission factor produces None, never 0
    assert compute_co2e_avoided_kg(4320.0, None) is None
    assert compute_co2e_avoided_kg(4320.0, 0.585) == 2527.2
    # FR-SUS-06: lead time gained
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(days=10)
    assert compute_lead_time_gained_days(t0, t1) == 10.0


def test_at10_mark_fixed_recovery_and_ledger_updates() -> None:
    """AT-10: mark fixed triggers repair, ledger records estimate, recovery closes order."""
    session = _session()
    cfg = AppConfig()  # default emission factor is None (unconfigured)
    session.add(Asset(id="CH-1", name="Chiller 1", type="chiller", rated_kw=350.0, criticality=0.9))

    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    # 14 days of healthy baseline readings (hourly) with small residual variance
    for i in range(48):
        session.add(
            ReadingSummaryModel(
                asset_id="CH-1",
                ts=base_ts + timedelta(hours=i),
                source_ts=base_ts + timedelta(hours=i),
                power=200.0,
                expected=200.0,
                residual=1.0 if i % 2 == 0 else -1.0,
                trust="TRUSTED",
                startup_flag=False,
            )
        )

    issue = Issue(
        asset_id="CH-1",
        kind="DRIFT",
        failure_risk=0.8,
        tenant_impact=0.9,
        energy_waste=0.1,
        score=0.69,
        excess_kw=25.0,
        time_left_low=8.0,
        time_left_high=12.0,
        status="AWAITING_TRIAL",
    )
    session.add(issue)

    # Also add a SENSOR_FAULT trial with no work order (counts as callout avoided)
    issue_sf = Issue(asset_id="CH-1", kind="SENSOR", score=0.2, excess_kw=0.0, status="AWAITING_TRIAL")
    session.add(issue_sf)
    session.flush()
    session.add(
        Trial(
            issue_id=issue_sf.id,
            verdict_json={"cause": "SENSOR_FAULT", "confidence": 0.9},
            disposition="HUMAN_REVIEW",
        )
    )
    session.add(ByteCounterModel(ts=base_ts, raw_bytes=100_000, summary_bytes=5_000, lane="MACHINE"))
    session.commit()

    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"repaired": True}))
    client = httpx.Client(base_url="http://sim.local", transport=transport)
    svc = WorkOrderService(session, cfg, hub=EventHub())

    wo = svc.create(issue.id, summary_en="Inspect CH-1", summary_ms="Periksa CH-1")
    wo = svc.transition(wo.id, FIXED, client)
    assert wo.state == FIXED

    # Add technician repair feedback
    session.add(
        Feedback(
            work_order_id=wo.id,
            confirmed_cause="LIGHTNING_DAMAGE",
            notes="Replaced SPD module and repaired controller board",
            false_alarm=False,
        )
    )
    # Add 26 hours of post-fix in-band readings so recovery confirms and closes order
    fixed_ts = wo.fixed_at or base_ts + timedelta(hours=47)
    for h in range(1, 27):
        session.add(
            ReadingSummaryModel(
                asset_id="CH-1",
                ts=fixed_ts + timedelta(hours=h),
                source_ts=fixed_ts + timedelta(hours=h),
                power=200.0,
                expected=200.0,
                residual=0.2,
                trust="TRUSTED",
                startup_flag=False,
            )
        )
    session.commit()

    closed = svc.check_recoveries("CH-1")
    assert wo.id in closed
    session.commit()
    session.refresh(wo)
    assert wo.state == CLOSED

    summary = build_ledger_summary(session, cfg)
    assert summary["available"] is True
    assert summary["label"] == "estimate"
    assert summary["emission_factor"]["configured"] is False
    assert summary["emission_factor"]["message"] == "emission factor not configured"

    by_metric = {m["metric"]: m for m in summary["metrics"]}
    assert by_metric["energy_saved_kwh"]["value"] > 0
    assert by_metric["energy_saved_kwh"]["label"] == "estimate"
    assert by_metric["co2e_avoided_kg"]["value"] is None
    assert by_metric["co2e_avoided_kg"]["message"] == "emission factor not configured"
    assert by_metric["parts_repaired_instead_of_replaced"]["value"] == 1
    assert by_metric["callouts_avoided"]["value"] == 1
    assert by_metric["data_not_sent_bytes"]["value"] == 95_000
    assert by_metric["lead_time_gained_days"]["value"] == 10.0

    # With a configured emission factor, CO2e is computed with source and year
    cfg_with_ef = AppConfig(
        ledger=LedgerConfig(
            grid_emission_factor_kg_per_kwh=0.585,
            emission_factor_source="Energy Commission Malaysia",
            emission_factor_year=2024,
        )
    )
    summary_ef = build_ledger_summary(session, cfg_with_ef)
    ef_by_metric = {m["metric"]: m for m in summary_ef["metrics"]}
    assert ef_by_metric["co2e_avoided_kg"]["value"] is not None
    assert ef_by_metric["co2e_avoided_kg"]["value"] > 0
    assert summary_ef["emission_factor"]["source"] == "Energy Commission Malaysia"
    assert summary_ef["emission_factor"]["year"] == 2024
