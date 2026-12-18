from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.services.adapters.workflow.initializer import TaskManagerInitializer
from infrahub.trigger.setup import template_fingerprint_locks

if TYPE_CHECKING:
    from tests.adapters.lock import LockTimeline

DISPLAY_LABEL_LOCK = "global.trigger-rules.configure-action-rules-display_label_jinja2"
HFID_LOCK = "global.trigger-rules.configure-action-rules-human_friendly_id"
FAMILY_LOCKS = frozenset({DISPLAY_LABEL_LOCK, HFID_LOCK})
NO_LOCK: frozenset[str] = frozenset()


@dataclass
class StartupCase:
    name: str
    is_initial_setup: bool
    is_primary_server: bool
    expected_calls: list[tuple[str, frozenset[str]]]


FIRST_START_CALLS = [
    ("setup task manager", NO_LOCK),
    ("setup identifiers", FAMILY_LOCKS),
    ("seed fingerprints", FAMILY_LOCKS),
]

STARTUP_CASES = [
    StartupCase(
        name="first-start-writes-identifiers-and-fingerprints-under-family-locks",
        is_initial_setup=True,
        is_primary_server=False,
        expected_calls=FIRST_START_CALLS,
    ),
    StartupCase(
        name="first-start-of-the-primary-server-is-a-first-start",
        is_initial_setup=True,
        is_primary_server=True,
        expected_calls=FIRST_START_CALLS,
    ),
    StartupCase(
        name="primary-server-restart-only-sets-up-the-task-manager",
        is_initial_setup=False,
        is_primary_server=True,
        expected_calls=[("setup task manager", NO_LOCK)],
    ),
    StartupCase(
        name="other-server-restart-does-nothing",
        is_initial_setup=False,
        is_primary_server=False,
        expected_calls=[],
    ),
]


class RecordingSteps:
    """Startup steps that record, at each call, its name and the locks held at that moment."""

    def __init__(self, timeline: LockTimeline) -> None:
        self.calls: list[tuple[str, frozenset[str]]] = []
        self._timeline = timeline

    def _record(self, name: str) -> None:
        self.calls.append((name, frozenset(self._timeline.currently_held())))

    async def setup(self) -> None:
        self._record("setup task manager")

    async def setup_identifiers(self) -> None:
        self._record("setup identifiers")

    async def seed(self) -> None:
        self._record("seed fingerprints")


@pytest.mark.parametrize("case", STARTUP_CASES, ids=lambda case: case.name)
async def test_initialize(case: StartupCase, recording_lock_timeline: LockTimeline) -> None:
    steps = RecordingSteps(timeline=recording_lock_timeline)
    initializer = TaskManagerInitializer(
        locks=template_fingerprint_locks,
        task_manager=steps,
        seeder=steps,
    )

    await initializer.initialize(is_initial_setup=case.is_initial_setup, is_primary_server=case.is_primary_server)

    assert steps.calls == case.expected_calls
    assert recording_lock_timeline.currently_held() == set()
