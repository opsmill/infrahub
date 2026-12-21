from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING, assert_never

from infrahub.workflows.constants import WorkflowPriority

if TYPE_CHECKING:
    from starlette.types import Scope

_PRIORITY_HEADER = b"x-priority"


class Priority(IntEnum):
    """Admission priority classes.

    Membership values are ordered so that a lower value means a higher priority:
    numeric comparison therefore yields priority comparison (``HIGH < MEDIUM < LOW``).
    """

    HIGH = 0
    MEDIUM = 1
    LOW = 2

    @property
    def label(self) -> str:
        """Prometheus ``priority`` label value for this class (``high``/``medium``/``low``)."""
        return self.name.lower()

    @property
    def workflow_priority(self) -> WorkflowPriority:
        """Workflow priority of the same class, which the database sessions of the request serve."""
        match self:
            case Priority.HIGH:
                return WorkflowPriority.HIGH
            case Priority.MEDIUM:
                return WorkflowPriority.MEDIUM
            case Priority.LOW:
                return WorkflowPriority.LOW
            case _:
                assert_never(self)


@dataclass(frozen=True)
class PriorityHeaderParseResult:
    """Outcome of parsing the priority request header.

    Kept distinct from ``Priority`` so adoption can be recorded without a second parse:
    ``was_explicit`` distinguishes a caller-supplied class from the ``MEDIUM`` default.
    """

    priority: Priority
    was_explicit: bool


def parse_priority(header_value: str | None) -> PriorityHeaderParseResult:
    """Classify a priority header value into a priority class.

    The match is case-insensitive and ignores surrounding whitespace. A missing, empty,
    whitespace-only, or unrecognized value resolves to ``MEDIUM`` with ``was_explicit=False``.
    This never raises.
    """
    if header_value is None:
        return PriorityHeaderParseResult(priority=Priority.MEDIUM, was_explicit=False)

    normalized = header_value.strip().upper()
    try:
        priority = Priority[normalized]
    except KeyError:
        return PriorityHeaderParseResult(priority=Priority.MEDIUM, was_explicit=False)

    return PriorityHeaderParseResult(priority=priority, was_explicit=True)


def parse_request_priority(scope: Scope) -> PriorityHeaderParseResult:
    """Classify an HTTP request by the value of its first priority header, which resolves to ``MEDIUM`` when absent."""
    return parse_priority(_read_priority_header(scope))


def _read_priority_header(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == _PRIORITY_HEADER:
            return value.decode("latin-1")
    return None
