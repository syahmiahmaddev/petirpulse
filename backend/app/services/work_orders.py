"""Work orders: state changes, the repair call and recovery confirmation (FR-WO-01..04).

The state rules live in ``backend/app/work_orders``; this service applies them
and talks to the simulator. Two rules from the design are enforced here:

* Moving a work order to ``FIXED`` calls the simulator's repair endpoint first
  (FR-WO-03, FR-SIM-10). If the simulator cannot be reached the state does not
  change: a work order that says "fixed" while the fault is still injected would
  be a lie (AI_CODING_RULES rule 3).
* ``CLOSED`` is reached only when recovery is confirmed: the residual stayed
  within ``k_sigma x sigma`` for ``recovery_hours`` (FR-WO-04). A request to
  close by hand is refused; the check runs as new readings arrive.
* ``fixed_at`` is a sensor timestamp, not a wall-clock one. It is the time of the
  newest reading stored for the asset when the order became ``FIXED``; only
  readings taken after it count towards recovery. The simulator's clock and the
  server's clock are different clocks, and the window must live on one of them.

``sigma`` is the standard deviation of the residuals over the asset's baseline
period (the first ``training_days`` of trusted, non-startup readings), the same
definition the edge trains with (TDD 4.3). The choice is recorded in
``docs/DECISIONS.md``.
"""

from __future__ import annotations

import logging
import math
import statistics
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.errors import ApiError
from backend.app.events import HUB, ISSUES, EventHub
from backend.app.ledger import record_work_order_fixed_entries
from backend.app.models import Issue, WorkOrder, utcnow
from backend.app.repositories import ops
from backend.app.services.issues import latest_trials
from backend.app.services.issues import summary as issue_summary
from backend.app.work_orders import (
    CLOSED,
    FIXED,
    IN_PROGRESS,
    OPEN,
    REJECTED,
    InvalidTransition,
    assert_transition,
)

logger = logging.getLogger("petirpulse.core")

SIM_REPAIR_PATH = "/repair"
SIM_TIMEOUT_S = 5.0
ACTIVE_STATES = (OPEN, IN_PROGRESS, FIXED)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def baseline_sigma(session: Session, asset_id: str, cfg: AppConfig) -> float | None:
    """Residual standard deviation over the asset's baseline period (TDD 4.3)."""
    interval = max(cfg.simulation.interval_minutes, 1)
    samples = cfg.chillersense.training_days * 24 * 60 // interval
    residuals = ops.baseline_residuals(session, asset_id, samples)
    if len(residuals) < 2:
        return None
    sigma = statistics.stdev(residuals)
    return sigma if sigma > 0 else None


def recovery_status(session: Session, order: WorkOrder, cfg: AppConfig) -> dict[str, Any]:
    """Why recovery is or is not confirmed for a ``FIXED`` or ``CLOSED`` work order.

    For a closed order the record is frozen at the window that closed it: only
    readings up to ``recovered_at`` are considered, so the order keeps saying why
    it closed even if the asset drifts again later.
    """
    issue = session.get(Issue, order.issue_id)
    fixed_at = _aware(order.fixed_at)
    recovered_at = _aware(order.recovered_at)
    base = {
        "state": order.state,
        "required_hours": cfg.chillersense.recovery_hours,
        "window_start": fixed_at.isoformat() if fixed_at is not None else None,
        "sigma": None,
        "band_kw": None,
        "hours_in_band": 0.0,
        "samples": 0,
        "confirmed": False,
        "reason": "not_fixed",
    }
    if issue is None or fixed_at is None or order.state not in (FIXED, CLOSED):
        return base
    sigma = baseline_sigma(session, issue.asset_id, cfg)
    rows = ops.residuals_since(session, issue.asset_id, fixed_at, until=recovered_at)
    base["samples"] = len(rows)
    if sigma is None:
        base["reason"] = "no_baseline"
        return base
    band = cfg.chillersense.k_sigma * sigma
    base["sigma"] = sigma
    base["band_kw"] = band
    if not rows:
        base["reason"] = "no_readings_since_fix"
        return base
    samples = [(_aware(row.ts), float(row.residual)) for row in rows]
    assert all(stamp is not None for stamp, _ in samples)
    newest = max(stamp for stamp, _ in samples)
    # Fail safe: a gap must not count as time spent within the band.
    interval = max(cfg.simulation.interval_minutes, 1)
    expected = cfg.chillersense.recovery_hours * 60 / interval
    # Only the trailing ``recovery_hours`` count: the residual must be in band
    # now and have stayed there for the whole window.
    cutoff = newest - timedelta(hours=cfg.chillersense.recovery_hours)
    window = [sample for sample in samples if sample[0] >= cutoff]
    # Hours continuously in band, counted back from the newest reading.
    run_start: datetime | None = None
    for stamp, residual in reversed(samples):
        if abs(residual) > band:
            break
        run_start = stamp
    if run_start is not None:
        base["hours_in_band"] = round((newest - run_start).total_seconds() / 3600.0, 3)
    if any(abs(residual) > band for _, residual in window):
        base["reason"] = "residual_outside_band"
        return base
    span_hours = (newest - min(stamp for stamp, _ in window)).total_seconds() / 3600.0
    if len(window) < max(2, math.ceil(expected / 2)):
        base["reason"] = "not_enough_readings"
        return base
    if span_hours < cfg.chillersense.recovery_hours:
        base["reason"] = "recovery_window_not_elapsed"
        return base
    base["confirmed"] = True
    base["reason"] = "residual_within_band_for_recovery_hours"
    base["window_end"] = newest.isoformat()
    return base


class WorkOrderService:
    """Applies work-order rules with one session and one event hub."""

    def __init__(self, session: Session, cfg: AppConfig, hub: EventHub | None = None) -> None:
        self.session = session
        self.cfg = cfg
        self.hub = hub if hub is not None else HUB

    def _publish(self, message_type: str, order: WorkOrder) -> None:
        self.hub.publish(ISSUES, message_type, self.to_dict(order))

    # -- creation ------------------------------------------------------------

    def create(self, issue_id: int, summary_en: str | None, summary_ms: str | None) -> WorkOrder:
        """FR-WO-01 (manual until the trial decides dispositions)."""
        issue = self.session.get(Issue, issue_id)
        if issue is None:
            raise ApiError(404, "not_found", f"issue {issue_id} does not exist")
        active = self.session.scalars(
            select(WorkOrder)
            .where(WorkOrder.issue_id == issue_id, WorkOrder.state.in_(ACTIVE_STATES))
            .limit(1)
        ).first()
        if active is not None:
            raise ApiError(
                409, "work_order_exists", f"issue {issue_id} already has work order {active.id}"
            )
        order = WorkOrder(
            issue_id=issue_id,
            state=OPEN,
            summary_en=summary_en,
            summary_ms=summary_ms,
        )
        self.session.add(order)
        self.session.commit()
        self.session.refresh(order)
        self._publish("work_order_created", order)
        return order

    # -- transitions ---------------------------------------------------------

    def transition(self, order_id: int, requested: str, http: httpx.Client) -> WorkOrder:
        """Move a work order to ``requested`` if the rules allow it."""
        order = self.session.get(WorkOrder, order_id)
        if order is None:
            raise ApiError(404, "not_found", f"work order {order_id} does not exist")
        try:
            assert_transition(order.state, requested)
        except InvalidTransition as exc:
            raise ApiError(409, "invalid_transition", str(exc)) from exc
        if requested == CLOSED:
            # Closing is earned by a confirmed recovery, never requested.
            raise ApiError(
                409,
                "recovery_not_confirmed",
                "a work order closes on its own once recovery is confirmed",
            )

        if requested == FIXED:
            # FR-WO-03 / FR-SIM-10: the fault is removed before the order says fixed.
            self._repair(order, http)
            order.state = FIXED
            order.fixed_at = self._recovery_window_start(order)
            # FR-SUS-01..06 / AT-10: record sustainability ledger estimates on fix.
            record_work_order_fixed_entries(self.session, order, self.cfg)
        elif requested == REJECTED:
            order.state = REJECTED
        else:
            order.state = IN_PROGRESS
        self.session.commit()
        self.session.refresh(order)
        self._publish("work_order_updated", order)
        return order

    def _recovery_window_start(self, order: WorkOrder) -> datetime:
        """Sensor time the recovery window is measured from (see module docstring).

        Readings carry the simulated clock, so the window starts at the sensor
        time of the newest reading already stored for the asset; readings that
        arrive later were taken after the repair. The wall clock is the fallback
        for an asset with no stored reading, which cannot recover anyway.
        """
        issue = self.session.get(Issue, order.issue_id)
        latest = ops.latest_summary(self.session, issue.asset_id) if issue is not None else None
        if latest is not None and latest.ts is not None:
            return _aware(latest.ts)
        return utcnow()

    def _repair(self, order: WorkOrder, http: httpx.Client) -> None:
        issue = self.session.get(Issue, order.issue_id)
        assert issue is not None
        try:
            response = http.post(SIM_REPAIR_PATH, json={"asset_id": issue.asset_id})
        except httpx.HTTPError as exc:
            raise ApiError(
                503, "simulator_unavailable", "simulator repair endpoint unreachable"
            ) from exc
        if not (200 <= response.status_code < 300):
            raise ApiError(
                502,
                "repair_failed",
                "simulator rejected the repair",
                {"status": response.status_code},
            )

    # -- recovery ------------------------------------------------------------

    def confirm_recovery(self, order: WorkOrder) -> bool:
        """FR-WO-04: close the order if the residual has stayed in band long enough."""
        if order.state != FIXED or order.recovered_at is not None:
            return False
        status = recovery_status(self.session, order, self.cfg)
        if not status["confirmed"]:
            return False
        # Sensor time of the reading that completed the window, on the same
        # clock as ``fixed_at`` and as every reading the window was judged on.
        order.recovered_at = datetime.fromisoformat(status["window_end"])
        order.state = CLOSED
        issue = self.session.get(Issue, order.issue_id)
        if issue is not None:
            issue.status = "RESOLVED"
            issue.updated_at = utcnow()
            trial = latest_trials(self.session, [issue.id]).get(issue.id)
            self.hub.publish(ISSUES, "issue_updated", issue_summary(issue, trial=trial))
        self._publish("work_order_updated", order)
        return True

    def check_recoveries(self, asset_id: str | None = None) -> list[int]:
        """Run the recovery check for every fixed order (for one asset, or all)."""
        closed: list[int] = []
        for order in ops.work_orders_awaiting_recovery(self.session, asset_id):
            if self.confirm_recovery(order):
                closed.append(order.id)
        return closed

    # -- views ---------------------------------------------------------------

    def to_dict(self, order: WorkOrder) -> dict[str, Any]:
        issue = self.session.get(Issue, order.issue_id)
        status = recovery_status(self.session, order, self.cfg)

        def iso(value: datetime | None) -> str | None:
            aware = _aware(value)
            return aware.isoformat() if aware is not None else None

        return {
            "id": order.id,
            "issue_id": order.issue_id,
            "asset_id": issue.asset_id if issue is not None else None,
            "state": order.state,
            "created_at": iso(order.created_at),
            "sent_at": iso(order.sent_at),
            "fixed_at": iso(order.fixed_at),
            "recovered_at": iso(order.recovered_at),
            "summary_en": order.summary_en,
            "summary_ms": order.summary_ms,
            "recovery": status,
            # Made by the demo seed, not by a trial: the phone labels it.
            "demo": bool(issue is not None and (issue.evidence_json or {}).get("demo_seed")),
        }


__all__ = [
    "ACTIVE_STATES",
    "SIM_REPAIR_PATH",
    "WorkOrderService",
    "baseline_sigma",
    "recovery_status",
]
