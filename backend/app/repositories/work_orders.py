"""Work-order repository (TR-DAT-05, FR-WO-01, FR-WO-02).

Only a deterministic WORK_ORDER disposition may call ``ensure_open``. Creation is
idempotent so a re-run trial never opens a second order for the same issue.
State transitions follow FR-WO-02 (OPEN, IN_PROGRESS, FIXED, CLOSED, REJECTED).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import Feedback, Override, Trial, WorkOrder

OPEN_STATES = ("OPEN", "SENT")

# FR-WO-02: valid work-order state transitions.
VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    "OPEN": frozenset({"IN_PROGRESS", "REJECTED", "CLOSED"}),
    "IN_PROGRESS": frozenset({"FIXED", "REJECTED", "CLOSED"}),
    "FIXED": frozenset({"CLOSED"}),
    "CLOSED": frozenset(),
    "REJECTED": frozenset(),
}


class InvalidTransitionError(ValueError):
    """A work-order state change is not in VALID_TRANSITIONS."""


class WorkOrderRepository:
    """Idempotent work-order creation and state transitions for one issue."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def open_for_issue(self, issue_id: int) -> WorkOrder | None:
        stmt = (
            select(WorkOrder)
            .where(WorkOrder.issue_id == issue_id, WorkOrder.state.in_(OPEN_STATES))
            .order_by(WorkOrder.id.asc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def ensure_open(self, issue_id: int) -> WorkOrder:
        """Return the existing open order, or create one."""
        existing = self.open_for_issue(issue_id)
        if existing is not None:
            return existing
        order = WorkOrder(issue_id=issue_id, state="OPEN")
        self.session.add(order)
        self.session.commit()
        self.session.refresh(order)
        return order

    def get(self, work_order_id: int) -> WorkOrder | None:
        return self.session.get(WorkOrder, work_order_id)

    def transition(self, work_order: WorkOrder, new_state: str) -> WorkOrder:
        """Apply a valid FR-WO-02 state transition and commit.

        Raises ``InvalidTransitionError`` when the move is not allowed.
        """
        if new_state not in VALID_TRANSITIONS.get(work_order.state, frozenset()):
            raise InvalidTransitionError(
                f"cannot move work order {work_order.id} from {work_order.state!r} to {new_state!r}"
            )
        work_order.state = new_state
        if new_state == "FIXED":
            work_order.fixed_at = datetime.now(UTC)
        self.session.commit()
        self.session.refresh(work_order)
        return work_order

    def mark_sent(self, work_order: WorkOrder) -> WorkOrder:
        """Record that the work order reached the phone channel (FR-NET-07)."""
        if work_order.sent_at is None:
            work_order.sent_at = datetime.now(UTC)
            self.session.commit()
            self.session.refresh(work_order)
        return work_order

    def record_feedback(
        self,
        work_order: WorkOrder,
        *,
        confirmed_cause: str,
        notes: str,
        false_alarm: bool,
        features: dict[str, object],
    ) -> Feedback:
        """Store a technician finding (FR-WO-07)."""
        feedback = Feedback(
            work_order_id=work_order.id,
            confirmed_cause=confirmed_cause,
            notes=notes,
            false_alarm=false_alarm,
            features_json=dict(features),
        )
        self.session.add(feedback)
        self.session.commit()
        self.session.refresh(feedback)
        return feedback

    def feedback_for(self, work_order_id: int) -> list[Feedback]:
        stmt = (
            select(Feedback)
            .where(Feedback.work_order_id == work_order_id)
            .order_by(Feedback.id.asc())
        )
        return list(self.session.scalars(stmt))

    def latest_trial_for_issue(self, issue_id: int) -> Trial | None:
        stmt = select(Trial).where(Trial.issue_id == issue_id).order_by(Trial.id.desc()).limit(1)
        return self.session.scalars(stmt).first()

    def override_rate(self) -> float:
        """Override rate = overrides / verdicts (FR-WO-06).

        ``verdicts`` is the count of trials with a non-null verdict. Returns
        0.0 when there are no verdicts yet.
        """
        verdicts = self.session.scalar(
            select(func.count(Trial.id)).where(Trial.verdict_json.is_not(None))
        )
        if not verdicts:
            return 0.0
        overrides = self.session.scalar(select(func.count(Override.id))) or 0
        return round(overrides / verdicts, 4)
