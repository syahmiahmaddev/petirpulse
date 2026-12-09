"""Work-order state machine (FR-WO-02, TDD 4.6). Pure rules, no database.

States: ``OPEN``, ``IN_PROGRESS``, ``FIXED``, ``CLOSED``, ``REJECTED``.

Allowed transitions::

    OPEN -> IN_PROGRESS -> FIXED -> CLOSED
    OPEN -> FIXED                     a quick fix, started and finished at once
    OPEN, IN_PROGRESS -> REJECTED    an operator rejects the work

``FIXED -> CLOSED`` happens only when recovery is confirmed (FR-WO-04); the
service never lets a request close a work order by hand. ``CLOSED`` and
``REJECTED`` are final.
"""

from __future__ import annotations

from typing import Literal

WorkOrderState = Literal["OPEN", "IN_PROGRESS", "FIXED", "CLOSED", "REJECTED"]

OPEN: WorkOrderState = "OPEN"
IN_PROGRESS: WorkOrderState = "IN_PROGRESS"
FIXED: WorkOrderState = "FIXED"
CLOSED: WorkOrderState = "CLOSED"
REJECTED: WorkOrderState = "REJECTED"

STATES: tuple[WorkOrderState, ...] = (OPEN, IN_PROGRESS, FIXED, CLOSED, REJECTED)

VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    OPEN: frozenset({IN_PROGRESS, FIXED, REJECTED}),
    IN_PROGRESS: frozenset({FIXED, REJECTED}),
    FIXED: frozenset({CLOSED}),
    CLOSED: frozenset(),
    REJECTED: frozenset(),
}


class InvalidTransition(Exception):
    """Raised when a request asks for a transition the rules do not allow."""

    def __init__(self, current: str, requested: str) -> None:
        allowed = ", ".join(sorted(VALID_TRANSITIONS.get(current, set()))) or "none"
        super().__init__(
            f"cannot move a work order from {current} to {requested} (allowed: {allowed})"
        )
        self.current = current
        self.requested = requested


def can_transition(current: str, requested: str) -> bool:
    if current not in VALID_TRANSITIONS or requested not in STATES:
        return False
    return requested in VALID_TRANSITIONS[current]


def assert_transition(current: str, requested: str) -> None:
    """Raise :class:`InvalidTransition` unless the move is allowed."""
    if not can_transition(current, requested):
        raise InvalidTransition(current, requested)


__all__ = [
    "CLOSED",
    "FIXED",
    "IN_PROGRESS",
    "OPEN",
    "REJECTED",
    "STATES",
    "VALID_TRANSITIONS",
    "InvalidTransition",
    "WorkOrderState",
    "assert_transition",
    "can_transition",
]
