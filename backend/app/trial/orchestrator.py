"""SIDANG MESIN trial orchestrator (TDD 5.5, TDD 5.6, FR-TR-01 to FR-TR-15).

Flow for one issue:

1. rate-limit the trial (``max_trials_per_hour``);
2. build the sanitized evidence packet (no ground truth can enter this module);
3. run Prosecutor, Defence and Witness concurrently, each with its configured
   timeout and one retry inside the agents;
4. run the Judge with the outputs and a note for every failed agent;
5. cap confidence at ``missing_agent_confidence_cap`` if any agent failed;
6. fall back to the cached Judge verdict on Judge failure, but never reuse a
   stale or mismatched entry, and never invent one;
7. let deterministic ``decide()`` choose the disposition, then apply side
   effects through repositories (idempotent work order and tickets);
8. persist the whole trial with timings, usage, attempts, model and prompt
   version, and log token counts.

A failed Witness always means UNTRUSTED and HUMAN_REVIEW, even if a cached
verdict exists. Only a live, non-degraded trial creates side effects.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.models import Issue
from backend.app.repositories.evidence import EvidenceRepository
from backend.app.repositories.tickets import (
    CONNECTIVITY_TICKET,
    SENSOR_TICKET,
    TicketRepository,
)
from backend.app.repositories.trials import TrialRepository
from backend.app.repositories.work_orders import WorkOrderRepository
from backend.app.summaries import ensure_work_order_summary
from backend.app.trial.agents import (
    AgentFailureError,
    AgentRun,
    run_defence,
    run_judge,
    run_prosecutor,
    run_witness,
)
from backend.app.trial.cache import VerdictCache
from backend.app.trial.decide import decide
from backend.app.trial.llm import mock_reasoning
from backend.app.trial.llm.base import LLMProvider, LLMUsage
from backend.app.trial.llm.openai_compatible import PACING_WINDOW_S
from backend.app.trial.packet import EvidencePacket, build_packet
from backend.app.trial.schemas import (
    AgentFailure,
    Argument,
    Cause,
    Disposition,
    Verdict,
    Witness,
)

logger = logging.getLogger(__name__)

WITNESS_UNAVAILABLE_REASON = "Sensor Witness unavailable"
NO_CACHED_VERDICT = "no cached verdict"
# Prefix of ``error`` (and the stored model name) for a rules-fallback verdict.
RULES_FALLBACK = "rules fallback"


class TrialRateLimitError(RuntimeError):
    """Too many trials started within the last configured hour."""


class TrialRateLimiter:
    """Simple in-process sliding-window limiter for trial starts."""

    def __init__(
        self,
        max_per_hour: int,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if max_per_hour < 1:
            raise ValueError("max_per_hour must be at least 1")
        self.max_per_hour = max_per_hour
        self._clock = clock or (lambda: datetime.now(UTC))
        self._events: deque[datetime] = deque()

    def acquire(self) -> None:
        """Record a trial start, or raise when the window is full."""
        current = self._clock()
        cutoff = current - timedelta(hours=1)
        while self._events and self._events[0] <= cutoff:
            self._events.popleft()
        if len(self._events) >= self.max_per_hour:
            raise TrialRateLimitError(f"trial rate limit reached ({self.max_per_hour} per hour)")
        self._events.append(current)


@lru_cache(maxsize=8)
def _default_limiter(max_per_hour: int) -> TrialRateLimiter:
    return TrialRateLimiter(max_per_hour)


@dataclass(frozen=True)
class TrialResult:
    """Outcome of one orchestrated trial."""

    trial_id: int
    disposition: Disposition
    review_flag: bool
    cached: bool
    mock: bool
    verdict: Verdict | None
    work_order_id: int | None
    ticket_ids: tuple[int, ...]
    error: str | None


@dataclass
class _AgentOutcome:
    role: str
    run: AgentRun[Any] | None = None
    failure: AgentFailureError | None = None
    duration_ms: float = 0.0


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)


def _budget_s(cfg: AppConfig) -> float:
    """Wall-clock guard per agent in case a provider ignores its own timeout."""
    trial = cfg.trial
    budget = trial.per_call_timeout_s * (1 + max(0, trial.retries_per_call)) + 1.0
    # Paced calls may first wait up to a minute for the provider's token budget.
    if cfg.llm.tokens_per_minute:
        budget += PACING_WINDOW_S * (1 + max(0, trial.retries_per_call))
    return budget


UNTRUSTED_IN_PACKET_REASON = "SensorDoctor marks a sensor on this asset UNTRUSTED."


def _evidence_sufficient(packet: Any) -> bool:
    """The packet's own coverage verdict; packets without one count as sufficient."""
    for item in packet.items:
        if item.section == "coverage":
            return bool(item.data.get("sufficient", True))
    return True


def _untrusted_sensor_evidence(packet: Any) -> list[str]:
    """Evidence ids of sensor-health items that list an UNTRUSTED sensor."""
    ids: list[str] = []
    for item in packet.items:
        if item.section != "sensor_health":
            continue
        sensors = item.data.get("sensors") or []
        if any(sensor.get("trust") == "UNTRUSTED" for sensor in sensors):
            ids.append(item.id)
    return ids


async def _timed(
    role: str,
    awaitable: Awaitable[AgentRun[Any]],
    budget_s: float,
) -> _AgentOutcome:
    started = time.perf_counter()
    try:
        run = await asyncio.wait_for(awaitable, timeout=budget_s)
    except AgentFailureError as exc:
        return _AgentOutcome(role=role, failure=exc, duration_ms=_elapsed_ms(started))
    except TimeoutError:
        failure = AgentFailure(role=role, error=f"timed out after {budget_s:.0f}s")
        error = AgentFailureError(failure, usage=LLMUsage(), attempts=1)
        return _AgentOutcome(role=role, failure=error, duration_ms=_elapsed_ms(started))
    return _AgentOutcome(role=role, run=run, duration_ms=_elapsed_ms(started))


def _timing(outcome: _AgentOutcome) -> dict[str, Any]:
    if outcome.run is not None:
        usage = outcome.run.usage
        attempts = outcome.run.attempts
        ok = True
        error: str | None = None
    else:
        assert outcome.failure is not None
        usage = outcome.failure.usage
        attempts = outcome.failure.attempts
        ok = False
        error = outcome.failure.failure.error
    return {
        "attempts": attempts,
        "duration_ms": outcome.duration_ms,
        "latency_ms": round(usage.latency_ms, 3),
        "tokens_in": usage.tokens_in,
        "tokens_out": usage.tokens_out,
        "model": usage.model,
        "ok": ok,
        "error": error,
    }


def _usage_of(outcome: _AgentOutcome) -> LLMUsage:
    if outcome.run is not None:
        return outcome.run.usage
    assert outcome.failure is not None
    return outcome.failure.usage


def _cap_confidence(verdict: Verdict, cap: float) -> Verdict:
    if verdict.confidence <= cap:
        return verdict
    return verdict.model_copy(update={"confidence": cap})


def _untrusted_sensor_id(session: Session, asset_id: str) -> str | None:
    for sensor in EvidenceRepository(session).sensors(asset_id):
        if sensor.trust != "TRUSTED":
            return sensor.id
    return None


def _apply_side_effects(
    session: Session,
    issue: Issue,
    verdict: Verdict,
    disposition: Disposition,
) -> tuple[int | None, tuple[int, ...]]:
    """Create the work order or ticket this verdict allows, idempotently."""
    work_order_id: int | None = None
    ticket_ids: list[int] = []

    if disposition is Disposition.WORK_ORDER:
        work_order_id = WorkOrderRepository(session).ensure_open(issue.id).id

    if verdict.cause is Cause.SENSOR_FAULT:
        sensor_id = _untrusted_sensor_id(session, issue.asset_id)
        ticket = TicketRepository(session).ensure_open(
            asset_id=issue.asset_id,
            kind=SENSOR_TICKET,
            sensor_id=sensor_id,
            reason=f"Sensor check required for {issue.asset_id} ({verdict.cause.value}).",
        )
        ticket_ids.append(ticket.id)
    elif verdict.cause is Cause.LINK_DOWN:
        ticket = TicketRepository(session).ensure_open(
            asset_id=issue.asset_id,
            kind=CONNECTIVITY_TICKET,
            reason=f"Connectivity check required for {issue.asset_id} ({verdict.cause.value}).",
        )
        ticket_ids.append(ticket.id)

    return work_order_id, tuple(ticket_ids)


async def _apply_side_effects_async(
    session: Session,
    issue: Issue,
    verdict: Verdict,
    disposition: Disposition,
    *,
    provider: LLMProvider | None = None,
    cfg: AppConfig | None = None,
) -> tuple[int | None, tuple[int, ...]]:
    """Apply side effects, then generate and cache the technician summary."""
    work_order_id, ticket_ids = _apply_side_effects(session, issue, verdict, disposition)
    if work_order_id is not None:
        order = WorkOrderRepository(session).get(work_order_id)
        if order is not None:
            await ensure_work_order_summary(
                session,
                order,
                issue=issue,
                verdict=verdict,
                provider=provider,
                cfg=cfg,
            )
    return work_order_id, ticket_ids


async def run_trial(
    session: Session,
    issue: Issue,
    provider: LLMProvider,
    cfg: AppConfig,
    *,
    now: datetime | None = None,
    cache: VerdictCache | None = None,
    rate_limiter: TrialRateLimiter | None = None,
    on_started: Callable[[Issue, EvidencePacket], Awaitable[None]] | None = None,
) -> TrialResult:
    """Run one complete SIDANG MESIN trial for ``issue``.

    Raises ``TrialRateLimitError`` before any work when the hourly limit is hit,
    and ``ValueError`` if the issue has no asset (packet cannot be built).

    ``on_started`` is an optional observer called once the packet exists and
    before any agent runs. The in-process trial row is written only on
    completion, so the callback must not expect a ``trial_id``. Its failures are
    logged and never abort the trial.
    """
    trial_cfg = cfg.trial
    limiter = rate_limiter or _default_limiter(trial_cfg.max_trials_per_hour)
    limiter.acquire()

    started_at = datetime.now(UTC)
    started_perf = time.perf_counter()
    packet = build_packet(issue, session, cfg, now=now)
    budget_s = _budget_s(cfg)

    if on_started is not None:
        try:
            await on_started(issue, packet)
        except Exception:  # observers must not abort a trial
            logger.exception("trial observer failed for issue %s", issue.id)

    # Run the three independent agents sequentially rather than concurrently:
    # the provider's per-minute token limit is easily exceeded by a burst of
    # parallel requests, and sequential calls leave room for 429 backoff.
    outcomes = [
        await _timed("PROSECUTOR", run_prosecutor(provider, packet, trial_cfg), budget_s),
        await _timed("DEFENCE", run_defence(provider, packet, trial_cfg), budget_s),
        await _timed("WITNESS", run_witness(provider, packet, trial_cfg), budget_s),
    ]
    by_role = {outcome.role: outcome for outcome in outcomes}

    prosecutor: Argument | None = (
        by_role["PROSECUTOR"].run.output if by_role["PROSECUTOR"].run else None
    )
    defence: Argument | None = by_role["DEFENCE"].run.output if by_role["DEFENCE"].run else None
    live_witness: Witness | None = by_role["WITNESS"].run.output if by_role["WITNESS"].run else None
    failures: list[AgentFailure] = [
        outcome.failure.failure for outcome in outcomes if outcome.failure is not None
    ]
    witness_failed = live_witness is None
    # Synthetic testimony for decide() only; never persisted as agent output.
    witness_for_decide = live_witness or Witness(
        trust="UNTRUSTED",
        reasons=[WITNESS_UNAVAILABLE_REASON],
        evidence_ids=[],
    )
    untrusted_ids = _untrusted_sensor_evidence(packet)
    if untrusted_ids and witness_for_decide.trust != "UNTRUSTED":
        # FR-TR-09 / FR-SD-09: SensorDoctor's own record outranks the Witness. If
        # the packet shows an UNTRUSTED sensor, the case goes to a human even when
        # the Witness (or a mock) says the data looks fine.
        witness_for_decide = Witness(
            trust="UNTRUSTED",
            reasons=[UNTRUSTED_IN_PACKET_REASON],
            evidence_ids=untrusted_ids,
        )

    judge_outcome = await _timed(
        "JUDGE",
        run_judge(
            provider,
            packet,
            trial_cfg,
            prosecutor=prosecutor,
            defence=defence,
            witness=live_witness,
            failures=failures,
        ),
        budget_s,
    )
    all_outcomes = [*outcomes, judge_outcome]
    failure_notes = [f"{failure.role}: {failure.error}" for failure in failures]
    if judge_outcome.failure is not None:
        failure_notes.append(f"JUDGE: {judge_outcome.failure.failure.error}")

    cached = False
    verdict: Verdict | None = None
    if judge_outcome.run is not None:
        verdict = judge_outcome.run.output
    else:
        verdict_cache = cache or VerdictCache()
        entry = verdict_cache.get(packet, trial_cfg.prompt_version)
        if entry is not None:
            verdict = entry.verdict
            cached = True

    rules_fallback = False
    if verdict is None and trial_cfg.rules_fallback:
        # Last resort: no live and no cached verdict. Fixed rules read this
        # asset's packet and propose a cause, labelled as such; a person always
        # decides (HUMAN_REVIEW) and nothing is created from it.
        proposal = mock_reasoning.answer("JUDGE", packet.as_json())
        if proposal is not None:
            verdict = Verdict.model_validate(proposal)
            rules_fallback = True

    if verdict is not None and failures and not rules_fallback:
        verdict = _cap_confidence(verdict, trial_cfg.missing_agent_confidence_cap)

    if verdict is None:
        disposition = Disposition.HUMAN_REVIEW
        review_flag = True
        error: str | None = NO_CACHED_VERDICT
    elif rules_fallback:
        disposition = Disposition.HUMAN_REVIEW
        review_flag = True
        error = f"{RULES_FALLBACK}: " + ("; ".join(failure_notes) or NO_CACHED_VERDICT)
    elif witness_failed:
        disposition = Disposition.HUMAN_REVIEW
        review_flag = True
        error = "; ".join(failure_notes) or WITNESS_UNAVAILABLE_REASON
    else:
        disposition, review_flag = decide(verdict, witness_for_decide, trial_cfg)
        error = "; ".join(failure_notes) or None
        if not _evidence_sufficient(packet):
            # Too little measured or reported data for an automatic decision:
            # a person decides, whatever the Judge concluded (FR-TR-09 spirit).
            disposition = Disposition.HUMAN_REVIEW
            review_flag = True

    work_order_id: int | None = None
    ticket_ids: tuple[int, ...] = ()
    if verdict is not None and not cached and not witness_failed and not rules_fallback:
        work_order_id, ticket_ids = await _apply_side_effects_async(
            session, issue, verdict, disposition, provider=provider, cfg=cfg
        )

    timings = {
        "agents": {outcome.role: _timing(outcome) for outcome in all_outcomes},
        "total_duration_ms": _elapsed_ms(started_perf),
    }
    total_in = sum(_usage_of(outcome).tokens_in for outcome in all_outcomes)
    total_out = sum(_usage_of(outcome).tokens_out for outcome in all_outcomes)
    judge_model = judge_outcome.run.usage.model if judge_outcome.run is not None else ""
    model = RULES_FALLBACK if rules_fallback else (judge_model or provider.model)
    mock = bool(getattr(provider, "is_mock", False))

    trial = TrialRepository(session).create(
        issue_id=issue.id,
        packet_json=packet.as_json(),
        prosecutor_json=prosecutor.model_dump(mode="json") if prosecutor else None,
        defence_json=defence.model_dump(mode="json") if defence else None,
        witness_json=live_witness.model_dump(mode="json") if live_witness else None,
        verdict_json=verdict.model_dump(mode="json") if verdict else None,
        disposition=disposition.value,
        review_flag=review_flag,
        cached=cached,
        mock=mock,
        model=model,
        prompt_version=trial_cfg.prompt_version,
        tokens_in=total_in,
        tokens_out=total_out,
        timings_json=timings,
        started_at=started_at,
        finished_at=datetime.now(UTC),
        error=error,
    )
    logger.info(
        "trial %s disposition=%s cached=%s mock=%s tokens_in=%s tokens_out=%s failures=%s",
        trial.id,
        disposition.value,
        cached,
        mock,
        total_in,
        total_out,
        ",".join(failure.role for failure in failures)
        + (",JUDGE" if judge_outcome.failure is not None else ""),
    )

    return TrialResult(
        trial_id=trial.id,
        disposition=disposition,
        review_flag=review_flag,
        cached=cached,
        mock=mock,
        verdict=verdict,
        work_order_id=work_order_id,
        ticket_ids=ticket_ids,
        error=error,
    )
