"""Issues: creation from anomaly candidates, ranking, overrides (FR-RK-01..07, FR-WO-05..06).

An anomaly candidate from the edge becomes an issue ranked by
``backend.app.ranking``. One open issue exists per asset and kind: a later
candidate for the same problem updates that issue's numbers instead of piling up
duplicates, so the list stays readable and still moves in real time (FR-RK-07).

Until Phase 6 every new issue is ``AWAITING_TRIAL`` and nothing creates a work
order automatically. The LLM trial will pick the cause and the disposition code
will decide what happens next. Neither exists yet, and this module does not
guess on their behalf (AI_CODING_RULES section 3.4).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from shared.schemas.messages_v1 import AnomalyCandidate
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.errors import ApiError
from backend.app.models import Issue, Override, Trial, WorkOrder, utcnow
from backend.app.ranking import RankInput, needs_review, rank, sort_ranked
from backend.app.repositories import ops

OVERRIDE_ACTIONS = ("approve", "reject", "override")
# Statuses an issue leaves the ranked list on. Until the trial exists the only
# other status is AWAITING_TRIAL.
CLOSED_STATUSES = ops.ISSUE_CLOSED_STATUSES


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _asset_numbers(cfg: AppConfig, asset_id: str) -> tuple[float, float, str | None]:
    asset = cfg.assets.get(asset_id)
    if asset is None:
        return 0.0, 0.0, None
    criticality = 0.5 if asset.criticality is None else float(asset.criticality)
    return float(asset.rated_kw or 0.0), criticality, asset.spd


def ingest_candidate(
    session: Session, candidate: AnomalyCandidate, cfg: AppConfig
) -> tuple[Issue, bool]:
    """Create or refresh the issue for a candidate; returns ``(issue, created)``."""
    if ops.ensure_asset(session, candidate.asset_id, cfg) is None:
        raise ApiError(422, "unknown_asset", f"asset {candidate.asset_id!r} is not configured")
    rated_kw, criticality, spd_id = _asset_numbers(cfg, candidate.asset_id)
    result = rank(
        RankInput(
            excess_kw=candidate.excess_kw,
            trend_kw_per_day=candidate.trend,
            rated_kw=rated_kw,
            criticality=criticality,
            spd_consumed_pct=ops.spd_consumed_pct(session, spd_id),
        ),
        cfg,
    )
    evidence = {
        "window_start": _iso(candidate.window_start),
        "window_end": _iso(candidate.window_end),
        "trend_kw_per_day": candidate.trend,
        "residual_stats": candidate.residual_stats,
        "ranking": {
            "residual_severity": result.residual_severity,
            "dose_fraction": result.dose_fraction,
            "trend_slope": result.trend_slope,
        },
    }

    issue = ops.open_issue(session, candidate.asset_id, candidate.kind)
    created = issue is None
    if issue is None:
        issue = Issue(asset_id=candidate.asset_id, kind=candidate.kind, status="AWAITING_TRIAL")
        session.add(issue)
    issue.failure_risk = result.failure_risk
    issue.tenant_impact = result.tenant_impact
    issue.energy_waste = result.energy_waste
    issue.score = result.score
    issue.excess_kw = candidate.excess_kw
    issue.time_left_low = candidate.time_left_low
    issue.time_left_high = candidate.time_left_high
    # A trial that asked for human review keeps that flag when the edge refreshes
    # the candidate; only a new trial may clear it.
    issue.review_flag = (
        needs_review(candidate.time_left_low, candidate.time_left_high, cfg)
        or issue.status == "HUMAN_REVIEW"
    )
    issue.evidence_json = evidence
    issue.updated_at = utcnow()
    session.flush()
    return issue, created


def apply_override(
    session: Session, issue_id: int, action: str, reason: str, new_cause: str | None
) -> Override:
    """FR-WO-05: store an approve, reject or override together with its reason."""
    issue = session.get(Issue, issue_id)
    if issue is None:
        raise ApiError(404, "not_found", f"issue {issue_id} does not exist")
    if action not in OVERRIDE_ACTIONS:
        raise ApiError(
            422, "invalid_action", f"action must be one of {', '.join(OVERRIDE_ACTIONS)}"
        )
    if action == "override" and not new_cause:
        raise ApiError(422, "new_cause_required", "an override must name the new cause")
    row = Override(
        issue_id=issue_id,
        action=action,
        new_cause=new_cause if action == "override" else None,
        reason=reason,
    )
    session.add(row)
    if action == "reject":
        # A rejected issue leaves the ranked list until a new candidate revives it.
        issue.status = "REJECTED"
        issue.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return row


def override_rate(session: Session) -> dict[str, Any]:
    """FR-WO-06: overrides divided by verdicts. Verdicts exist from Phase 6 on.

    The rate is ``None`` rather than 0 while there are no verdicts: a zero
    would claim a measured rate that has not been measured.
    """
    overrides = len(session.scalars(select(Override)).all())
    verdicts = len(session.scalars(select(Trial).where(Trial.verdict_json.is_not(None))).all())
    return {
        "overrides": overrides,
        "verdicts": verdicts,
        "rate": (overrides / verdicts) if verdicts else None,
    }


def latest_trials(session: Session, issue_ids: list[int]) -> dict[int, Trial]:
    """The newest trial per issue, for the verdict shown beside each row."""
    if not issue_ids:
        return {}
    latest: dict[int, Trial] = {}
    rows = session.scalars(select(Trial).where(Trial.issue_id.in_(issue_ids)).order_by(Trial.id))
    for trial in rows:
        latest[trial.issue_id] = trial
    return latest


def _verdict_action(verdict: dict[str, Any] | None) -> str | None:
    actions = (verdict or {}).get("actions") or []
    return str(actions[0]) if actions else None


def summary(issue: Issue, action: str | None = None, trial: Trial | None = None) -> dict[str, Any]:
    """One row of the ranked list (FR-RK-06).

    ``trial`` is the issue's latest SIDANG MESIN trial; its verdict and first
    recommended action travel with the row, so the dashboard shows the outcome
    without a second request. No trial means no verdict, never a guessed one.
    """
    verdict = trial.verdict_json if trial is not None else None
    return {
        "id": issue.id,
        "asset_id": issue.asset_id,
        "kind": issue.kind,
        "status": issue.status,
        "score": issue.score,
        "failure_risk": issue.failure_risk,
        "tenant_impact": issue.tenant_impact,
        "energy_waste": issue.energy_waste,
        "excess_kw": issue.excess_kw,
        "time_left_days": {"low": issue.time_left_low, "high": issue.time_left_high},
        "review_flag": issue.review_flag,
        "verdict": verdict,
        "disposition": trial.disposition if trial is not None else None,
        "trial_id": trial.id if trial is not None else None,
        "cached": bool(trial.cached) if trial is not None else False,
        "mock": bool(trial.mock) if trial is not None else False,
        "recommended_action": action or _verdict_action(verdict),
        "created_at": _iso(issue.created_at),
        "updated_at": _iso(issue.updated_at),
    }


def ranked_issues(session: Session) -> list[Issue]:
    """Open issues, best score first, ties broken by failure risk (FR-RK-05)."""
    issues = list(
        session.scalars(
            select(Issue).where(Issue.status.not_in(CLOSED_STATUSES)).order_by(Issue.id)
        )
    )
    ranked = sort_ranked(issues)  # Issue rows expose score and failure_risk
    return list(ranked)


def issue_detail(session: Session, issue: Issue, cfg: AppConfig) -> dict[str, Any]:
    """FR-RK-06: asset, verdict, evidence, action, time-left range and status."""
    asset = cfg.assets.get(issue.asset_id)
    work_orders = session.scalars(
        select(WorkOrder).where(WorkOrder.issue_id == issue.id).order_by(WorkOrder.id)
    ).all()
    overrides = session.scalars(
        select(Override).where(Override.issue_id == issue.id).order_by(Override.id)
    ).all()
    trials = session.scalars(
        select(Trial).where(Trial.issue_id == issue.id).order_by(Trial.id)
    ).all()
    detail = summary(issue, trial=trials[-1] if trials else None)
    detail.update(
        {
            "asset_type": asset.type if asset is not None else None,
            "rated_kw": asset.rated_kw if asset is not None else None,
            "criticality": asset.criticality if asset is not None else None,
            "evidence": issue.evidence_json,
            "work_orders": [_work_order_brief(order) for order in work_orders],
            "overrides": [_override_brief(row) for row in overrides],
            "trials": [trial.id for trial in trials],
            "override_rate": override_rate(session),
        }
    )
    return detail


def _work_order_brief(order: WorkOrder) -> dict[str, Any]:
    return {
        "id": order.id,
        "state": order.state,
        "created_at": _iso(order.created_at),
        "fixed_at": _iso(order.fixed_at),
        "recovered_at": _iso(order.recovered_at),
    }


def _override_brief(row: Override) -> dict[str, Any]:
    return {
        "id": row.id,
        "action": row.action,
        "new_cause": row.new_cause,
        "reason": row.reason,
        "ts": _iso(row.ts),
    }


__all__ = [
    "CLOSED_STATUSES",
    "OVERRIDE_ACTIONS",
    "apply_override",
    "ingest_candidate",
    "issue_detail",
    "override_rate",
    "ranked_issues",
    "summary",
]
