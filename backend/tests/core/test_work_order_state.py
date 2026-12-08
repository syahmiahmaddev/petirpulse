"""Work-order state machine tests (FR-WO-02, TDD 4.6)."""

from __future__ import annotations

import pytest

from backend.app import work_orders as wo
from backend.app.work_orders import (
    CLOSED,
    FIXED,
    IN_PROGRESS,
    OPEN,
    REJECTED,
    STATES,
    InvalidTransition,
    can_transition,
)

VALID = [
    (OPEN, IN_PROGRESS),
    (OPEN, FIXED),
    (OPEN, REJECTED),
    (IN_PROGRESS, FIXED),
    (IN_PROGRESS, REJECTED),
    (FIXED, CLOSED),
]


@pytest.mark.parametrize(("current", "requested"), VALID)
def test_allowed_transitions(current: str, requested: str) -> None:
    assert can_transition(current, requested) is True
    wo.assert_transition(current, requested)


@pytest.mark.parametrize("state", STATES)
def test_every_other_pair_is_refused(state: str) -> None:
    for other in STATES:
        if (state, other) in VALID or other == state:
            continue
        assert can_transition(state, other) is False, (state, other)
        with pytest.raises(InvalidTransition) as excinfo:
            wo.assert_transition(state, other)
        assert excinfo.value.current == state
        assert excinfo.value.requested == other


@pytest.mark.parametrize("terminal", [CLOSED, REJECTED])
def test_terminal_states_are_final(terminal: str) -> None:
    """A closed or rejected work order never moves again."""
    assert all(can_transition(terminal, other) is False for other in STATES)


def test_fixed_cannot_go_back_to_open_or_in_progress() -> None:
    assert can_transition(FIXED, OPEN) is False
    assert can_transition(FIXED, IN_PROGRESS) is False


def test_unknown_states_are_refused() -> None:
    assert can_transition(OPEN, "DONE") is False
    assert can_transition("DONE", OPEN) is False
    with pytest.raises(InvalidTransition):
        wo.assert_transition(OPEN, "DONE")


def test_transition_error_names_both_states() -> None:
    with pytest.raises(InvalidTransition, match="OPEN") as excinfo:
        wo.assert_transition(OPEN, CLOSED)
    assert "CLOSED" in str(excinfo.value)
