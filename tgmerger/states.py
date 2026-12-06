"""Merge job states and the allowed moves between them."""

from __future__ import annotations

from enum import Enum


class JobState(str, Enum):
    AWAITING_ORDER = "awaiting_order"
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATES = frozenset({JobState.AWAITING_ORDER, JobState.QUEUED, JobState.RUNNING})

_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.AWAITING_ORDER: frozenset({JobState.QUEUED, JobState.CANCELLED}),
    JobState.QUEUED: frozenset({JobState.RUNNING, JobState.CANCELLED}),
    JobState.RUNNING: frozenset(
        {JobState.DONE, JobState.FAILED, JobState.CANCELLED, JobState.QUEUED}
    ),
    JobState.FAILED: frozenset({JobState.QUEUED}),
    JobState.DONE: frozenset(),
    JobState.CANCELLED: frozenset(),
}


class InvalidTransition(Exception):
    pass


def can_transition(a: JobState, b: JobState) -> bool:
    return b in _TRANSITIONS[a]
