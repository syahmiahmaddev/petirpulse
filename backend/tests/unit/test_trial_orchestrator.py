"""Trial orchestrator tests with the mock provider (AT-06 to AT-09, AT-11).

No network and no API key are needed: every agent call goes through
``MockLLMProvider``, whose outputs are marked ``mock=true``.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import AppConfig, load_config
from backend.app.db import Base, apply_additive_schema_updates
from backend.app.models import (
    Asset,
    DoseState,
    Issue,
    ReadingSummaryModel,
    Sensor,
    SurgeEventModel,
    Ticket,
    Trial,
    WorkOrder,
)
from backend.app.trial.cache import VerdictCache, packet_fingerprint
from backend.app.trial.llm.base import LLMProviderError
from backend.app.trial.llm.mock import MockLLMProvider
from backend.app.trial.orchestrator import (
    TrialRateLimiter,
    TrialRateLimitError,
    run_trial,
)
from backend.app.trial.packet import build_packet
from backend.app.trial.schemas import Disposition

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
TIME_LEFT = (20, 30)


def judge_payload(**overrides: Any) -> dict[str, Any]:
    verdict: dict[str, Any] = {
        "cause": "LIGHTNING_DAMAGE",
        "confidence": 0.8,
        "priority": "HIGH",
        "reason": "A lightning surge damaged the asset (E1, E5).",
        "actions": ["Inspect the SPD and controller board."],
        "time_left_days": list(TIME_LEFT),
        "needs_human_confirmation": False,
    }
    verdict.update(overrides)
    return verdict


READINGS = 24


@pytest.fixture()
def session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as db:
        yield db


@pytest.fixture()
def app_config() -> AppConfig:
    return load_config()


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
    # One day of hourly readings: enough evidence for an automatic decision.
    for index in range(READINGS):
        ts = NOW - timedelta(hours=READINGS - index)
        session.add(
            ReadingSummaryModel(
                asset_id="CH-1",
                ts=ts,
                source_ts=ts,
                power=300.0 + index,
                expected=300.0,
                residual=float(index),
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
        time_left_low=TIME_LEFT[0],
        time_left_high=TIME_LEFT[1],
        created_at=NOW,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def fresh_limiter(cfg: AppConfig) -> TrialRateLimiter:
    return TrialRateLimiter(cfg.trial.max_trials_per_hour)


def provider(**responses: list[Any]) -> MockLLMProvider:
    return MockLLMProvider(responses=responses)


def cache_for(issue: Issue, session: Session, cfg: AppConfig, tmp_path: Path) -> VerdictCache:
    fingerprint = packet_fingerprint(build_packet(issue, session, cfg, now=NOW))
    entry = {
        "packet_fingerprint": fingerprint,
        "prompt_version": cfg.trial.prompt_version,
        "model": "real-model-1",
        "source": "real_trial",
        "generated_at": NOW.isoformat(),
        "mock": False,
        "verdict": {
            "cause": "LIGHTNING_DAMAGE",
            "confidence": 0.8,
            "priority": "HIGH",
            "reason": "Surge evidence (E1, E5).",
            "actions": ["Inspect the SPD."],
            "time_left_days": list(TIME_LEFT),
            "needs_human_confirmation": False,
        },
    }
    path = tmp_path / "verdicts.json"
    path.write_text(json.dumps({fingerprint: entry}), encoding="utf-8")
    return VerdictCache(path)


def latest_trial(session: Session, issue: Issue) -> Trial:
    session.expire_all()
    stmt = select(Trial).where(Trial.issue_id == issue.id).order_by(Trial.id.desc()).limit(1)
    trial = session.scalars(stmt).first()
    assert trial is not None
    return trial


@pytest.mark.asyncio
async def test_trial_runs_four_agents_and_persists_everything(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload()]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.WORK_ORDER
    assert result.review_flag is False
    assert result.cached is False
    assert result.mock is True
    assert result.work_order_id is not None

    trial = latest_trial(session, issue)
    assert trial.disposition == "WORK_ORDER"
    assert trial.cached is False
    assert trial.mock is True
    assert trial.model == "mock-v1"
    assert trial.prompt_version == app_config.trial.prompt_version
    assert trial.packet_json["items"][0]["section"] == "issue"
    assert trial.prosecutor_json is not None
    assert trial.defence_json is not None
    assert trial.witness_json is not None
    assert trial.verdict_json is not None
    assert trial.verdict_json["confidence"] == 0.8
    assert trial.tokens_in > 0
    assert trial.tokens_out > 0
    assert trial.error is None

    agents = trial.timings_json["agents"]
    assert set(agents) == {"PROSECUTOR", "DEFENCE", "WITNESS", "JUDGE"}
    assert agents["JUDGE"]["attempts"] == 1
    assert agents["JUDGE"]["ok"] is True
    assert agents["JUDGE"]["model"] == "mock-v1"
    assert trial.timings_json["total_duration_ms"] >= 0

    work_orders = list(session.scalars(select(WorkOrder)))
    assert len(work_orders) == 1


@pytest.mark.asyncio
async def test_rerun_reuses_the_open_work_order(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    first = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload()]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )
    second = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload()]),
        app_config,
        now=NOW + timedelta(minutes=5),
        rate_limiter=fresh_limiter(app_config),
    )

    assert first.work_order_id == second.work_order_id
    assert len(list(session.scalars(select(WorkOrder)))) == 1
    assert len(list(session.scalars(select(Trial)))) == 2
    assert issue.status == "AWAITING_TRIAL"


@pytest.mark.asyncio
async def test_wide_range_adds_review_flag(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    issue.time_left_low, issue.time_left_high = 10, 40
    session.commit()
    payload = judge_payload(time_left_days=[10, 40])

    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[payload]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.WORK_ORDER
    assert result.review_flag is True


@pytest.mark.asyncio
async def test_missing_agent_caps_confidence_and_creates_no_work_order(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    result = await run_trial(
        session,
        issue,
        provider(
            DEFENCE=[LLMProviderError("down"), LLMProviderError("down")],
            JUDGE=[judge_payload(confidence=0.9)],
        ),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.MONITOR
    assert result.work_order_id is None
    assert result.verdict is not None
    assert result.verdict.confidence == app_config.trial.missing_agent_confidence_cap
    trial = latest_trial(session, issue)
    assert trial.verdict_json["confidence"] == 0.5
    assert trial.defence_json is None
    assert trial.timings_json["agents"]["DEFENCE"]["ok"] is False
    assert trial.timings_json["agents"]["DEFENCE"]["attempts"] == 2
    assert len(list(session.scalars(select(WorkOrder)))) == 0


@pytest.mark.asyncio
async def test_witness_failure_forces_human_review_even_with_cached_verdict(
    session: Session, issue: Issue, app_config: AppConfig, tmp_path: Path
) -> None:
    cache = cache_for(issue, session, app_config, tmp_path)
    result = await run_trial(
        session,
        issue,
        provider(
            WITNESS=[LLMProviderError("witness down"), LLMProviderError("witness down")],
            JUDGE=[LLMProviderError("judge down"), LLMProviderError("judge down")],
        ),
        app_config,
        now=NOW,
        cache=cache,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.HUMAN_REVIEW
    assert result.review_flag is True
    assert result.cached is True
    assert result.verdict is not None
    assert result.work_order_id is None
    trial = latest_trial(session, issue)
    assert trial.witness_json is None  # synthetic witness is never persisted
    assert len(list(session.scalars(select(WorkOrder)))) == 0


@pytest.mark.asyncio
async def test_judge_timeout_uses_matching_cached_verdict(
    session: Session, issue: Issue, app_config: AppConfig, tmp_path: Path
) -> None:
    cache = cache_for(issue, session, app_config, tmp_path)
    result = await run_trial(
        session,
        issue,
        provider(
            JUDGE=[LLMProviderError("timed out"), LLMProviderError("timed out")],
        ),
        app_config,
        now=NOW,
        cache=cache,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.cached is True
    assert result.disposition is Disposition.WORK_ORDER
    assert result.verdict is not None
    assert result.error is not None and "JUDGE" in result.error
    trial = latest_trial(session, issue)
    assert trial.cached is True
    assert trial.verdict_json["cause"] == "LIGHTNING_DAMAGE"
    # A cached run must not act on stale data.
    assert len(list(session.scalars(select(WorkOrder)))) == 0


@pytest.mark.asyncio
async def test_judge_failure_without_cache_fails_safely(
    session: Session, issue: Issue, app_config: AppConfig, tmp_path: Path
) -> None:
    app_config.trial.rules_fallback = False
    empty_cache = VerdictCache(tmp_path / "verdicts.json")
    result = await run_trial(
        session,
        issue,
        provider(
            JUDGE=[LLMProviderError("timed out"), LLMProviderError("timed out")],
        ),
        app_config,
        now=NOW,
        cache=empty_cache,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.HUMAN_REVIEW
    assert result.review_flag is True
    assert result.cached is False
    assert result.verdict is None
    assert result.error == "no cached verdict"
    trial = latest_trial(session, issue)
    assert trial.verdict_json is None
    assert trial.disposition == "HUMAN_REVIEW"
    assert not empty_cache.path.exists()


@pytest.mark.asyncio
async def test_mismatched_cached_verdict_is_not_reused(
    session: Session, issue: Issue, app_config: AppConfig, tmp_path: Path
) -> None:
    app_config.trial.rules_fallback = False
    cache = cache_for(issue, session, app_config, tmp_path)
    issue.time_left_low, issue.time_left_high = 21, 30
    session.commit()

    result = await run_trial(
        session,
        issue,
        provider(
            JUDGE=[LLMProviderError("timed out"), LLMProviderError("timed out")],
        ),
        app_config,
        now=NOW,
        cache=cache,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.cached is False
    assert result.disposition is Disposition.HUMAN_REVIEW
    assert result.error == "no cached verdict"


@pytest.mark.asyncio
async def test_sensor_fault_creates_one_idempotent_ticket(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    payload = judge_payload(cause="SENSOR_FAULT", confidence=0.9)

    first = await run_trial(
        session,
        issue,
        provider(JUDGE=[payload]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )
    second = await run_trial(
        session,
        issue,
        provider(JUDGE=[payload]),
        app_config,
        now=NOW + timedelta(minutes=1),
        rate_limiter=fresh_limiter(app_config),
    )

    assert first.disposition is Disposition.MONITOR
    assert first.work_order_id is None
    assert first.ticket_ids == second.ticket_ids
    tickets = list(session.scalars(select(Ticket)))
    assert len(tickets) == 1
    assert tickets[0].kind == "SENSOR"
    assert tickets[0].sensor_id == "S-CH-1-POWER"
    assert len(list(session.scalars(select(WorkOrder)))) == 0


@pytest.mark.asyncio
async def test_link_down_creates_a_connectivity_ticket(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload(cause="LINK_DOWN", confidence=0.9)]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.MONITOR
    tickets = list(session.scalars(select(Ticket)))
    assert len(tickets) == 1
    assert tickets[0].kind == "CONNECTIVITY"
    assert tickets[0].sensor_id is None


@pytest.mark.asyncio
async def test_normal_load_logs_only(session: Session, issue: Issue, app_config: AppConfig) -> None:
    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload(cause="NORMAL_LOAD", confidence=0.9)]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )

    assert result.disposition is Disposition.MONITOR
    assert result.work_order_id is None
    assert result.ticket_ids == ()
    assert len(list(session.scalars(select(WorkOrder)))) == 0
    assert len(list(session.scalars(select(Ticket)))) == 0


@pytest.mark.asyncio
async def test_rate_limit_blocks_the_second_trial(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    limiter = TrialRateLimiter(1)
    await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload()]),
        app_config,
        now=NOW,
        rate_limiter=limiter,
    )

    with pytest.raises(TrialRateLimitError):
        await run_trial(
            session,
            issue,
            provider(JUDGE=[judge_payload()]),
            app_config,
            now=NOW,
            rate_limiter=limiter,
        )

    assert len(list(session.scalars(select(Trial)))) == 1


def test_additive_schema_update_adds_missing_timings_column(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}", future=True)
    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE trials (id INTEGER PRIMARY KEY, issue_id INTEGER NOT NULL)")
        )

    apply_additive_schema_updates(engine)
    apply_additive_schema_updates(engine)  # idempotent

    columns = {column["name"] for column in inspect(engine).get_columns("trials")}
    assert "timings_json" in columns


@pytest.mark.asyncio
async def test_thin_evidence_goes_to_human_review_without_a_work_order(
    session: Session, issue: Issue, app_config: AppConfig
) -> None:
    # More readings required than the fixture holds, and no inspection: too thin.
    app_config.trial.min_evidence_readings = READINGS + 1
    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[judge_payload()]),
        app_config,
        now=NOW,
        rate_limiter=fresh_limiter(app_config),
    )
    assert result.disposition is Disposition.HUMAN_REVIEW
    assert result.review_flag is True
    assert result.work_order_id is None
    coverage = latest_trial(session, issue).packet_json["items"][-1]
    assert coverage["section"] == "coverage"
    assert coverage["data"]["sufficient"] is False


@pytest.mark.asyncio
async def test_judge_failure_falls_back_to_labelled_rules_for_a_person(
    session: Session, issue: Issue, app_config: AppConfig, tmp_path: Path
) -> None:
    app_config.trial.rules_fallback = True
    result = await run_trial(
        session,
        issue,
        provider(JUDGE=[LLMProviderError("429"), LLMProviderError("429")]),
        app_config,
        now=NOW,
        cache=VerdictCache(tmp_path / "verdicts.json"),
        rate_limiter=fresh_limiter(app_config),
    )
    assert result.verdict is not None
    assert result.disposition is Disposition.HUMAN_REVIEW
    assert result.work_order_id is None
    assert result.error is not None and result.error.startswith("rules fallback")
    trial = latest_trial(session, issue)
    assert trial.model == "rules fallback"
    assert trial.verdict_json is not None
