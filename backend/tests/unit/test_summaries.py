"""Technician summary tests (FR-WO-08)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import load_config
from backend.app.db import Base
from backend.app.models import Issue, WorkOrder
from backend.app.summaries import (
    ensure_work_order_summary,
    generate_technician_summary,
    template_summary,
)
from backend.app.trial.llm.mock import MockLLMProvider

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as db:
        yield db


def test_template_summary_contains_reason_and_actions() -> None:
    issue = Issue(id=1, asset_id="CH-1", kind="DRIFT", excess_kw=10.0)
    verdict = {
        "cause": "LIGHTNING_DAMAGE",
        "confidence": 0.8,
        "priority": "HIGH",
        "reason": "Lightning damaged the controller (E1).",
        "actions": ["Inspect the SPD."],
        "time_left_days": [20, 30],
        "needs_human_confirmation": False,
    }
    en, ms = template_summary(issue, verdict)
    assert "Lightning damaged the controller" in en
    assert "Inspect the SPD." in en
    assert "Ringkasan" in ms


def test_generate_summary_uses_provider_and_caches(session: Session) -> None:
    issue = Issue(id=1, asset_id="CH-1", kind="DRIFT", excess_kw=10.0)
    session.add(issue)
    session.commit()
    order = WorkOrder(issue_id=issue.id, state="OPEN")
    session.add(order)
    session.commit()
    session.refresh(order)

    provider = MockLLMProvider(
        responses={
            "SUMMARY": [{"summary_en": "English summary.", "summary_ms": "Ringkasan Melayu."}]
        }
    )
    en, ms = asyncio.run(
        generate_technician_summary(
            provider, load_config(), issue=issue, work_order=order, verdict=None
        )
    )
    assert en == "English summary."
    assert ms == "Ringkasan Melayu."

    # Cached: second call does not overwrite existing values.
    order.summary_en = "cached-en"
    order.summary_ms = "cached-ms"
    session.commit()
    result = asyncio.run(
        ensure_work_order_summary(
            session, order, issue=issue, verdict=None, provider=provider, cfg=load_config()
        )
    )
    assert result.summary_en == "cached-en"
    assert result.summary_ms == "cached-ms"
