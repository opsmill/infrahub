from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.template_fingerprint.models import SchemaFingerprints, TemplateFamily
from infrahub.trigger.catalogue import builtin_triggers
from infrahub.trigger.configurator import TriggerConfigurator
from infrahub.trigger.setup import template_fingerprint_locks

if TYPE_CHECKING:
    from collections.abc import Sequence

    from prefect.events.schemas.automations import Automation

    from infrahub.trigger.models import TriggerDefinition
    from tests.adapters.lock import LockTimeline

DISPLAY_LABEL_LOCK = "global.trigger-rules.configure-action-rules-display_label_jinja2"
HFID_LOCK = "global.trigger-rules.configure-action-rules-human_friendly_id"
FAMILY_LOCKS = frozenset({DISPLAY_LABEL_LOCK, HFID_LOCK})
OTHER_TRIGGER, DISPLAY_LABEL_TRIGGER, HFID_TRIGGER = builtin_triggers[:3]
RECORDED = 3


class RecordingCollaborators:
    """Collaborators that record, at each call, its name and the locks held at that moment."""

    def __init__(self, timeline: LockTimeline, branch_names: list[str], configure_error: Exception | None) -> None:
        self.calls: list[tuple[str, frozenset[str]]] = []
        self.recorded_schemas: list[SchemaFingerprints] = []
        self.configured: list[TriggerDefinition] = []
        self._timeline = timeline
        self._branch_names = branch_names
        self._configure_error = configure_error

    def _record(self, name: str) -> None:
        self.calls.append((name, frozenset(self._timeline.currently_held())))

    async def load(self) -> dict[str, SchemaBranch]:
        self._record("load stored schemas")
        return {name: SchemaBranch(cache={}, name=name) for name in self._branch_names}

    async def gather(self) -> list[TriggerDefinition]:
        self._record("gather template triggers")
        return [DISPLAY_LABEL_TRIGGER, HFID_TRIGGER]

    async def read_all(self) -> list[Automation]:
        self._record("read automations")
        return []

    async def record_missing(self, automations: Sequence[Automation], schemas: Sequence[SchemaFingerprints]) -> int:
        self._record("record fingerprints")
        self.recorded_schemas = list(schemas)
        return RECORDED

    async def configure(self, triggers: Sequence[TriggerDefinition]) -> None:
        self._record("configure triggers")
        self.configured = list(triggers)
        if self._configure_error:
            raise self._configure_error


def _configurator(collaborators: RecordingCollaborators) -> TriggerConfigurator:
    return TriggerConfigurator(
        locks=template_fingerprint_locks,
        schema_loader=collaborators,
        template_trigger_gatherer=collaborators,
        automations=collaborators,
        recorder=collaborators,
    )


async def test_reloads_reads_records_and_configures_in_order_under_both_family_locks(
    recording_lock_timeline: LockTimeline,
) -> None:
    """A display label or HFID setup for a newer schema must not write between the read and the forced update."""
    collaborators = RecordingCollaborators(
        timeline=recording_lock_timeline, branch_names=["main", "altered"], configure_error=None
    )

    created = await _configurator(collaborators).configure_all(other_triggers=[OTHER_TRIGGER])

    assert created == RECORDED
    assert collaborators.calls == [
        ("load stored schemas", FAMILY_LOCKS),
        ("gather template triggers", FAMILY_LOCKS),
        ("read automations", FAMILY_LOCKS),
        ("record fingerprints", FAMILY_LOCKS),
        ("configure triggers", FAMILY_LOCKS),
    ]
    assert recording_lock_timeline.currently_held() == set()


async def test_records_the_branches_that_the_reload_brings_in_scope(recording_lock_timeline: LockTimeline) -> None:
    collaborators = RecordingCollaborators(
        timeline=recording_lock_timeline, branch_names=["main", "altered"], configure_error=None
    )

    await _configurator(collaborators).configure_all(other_triggers=[OTHER_TRIGGER])

    assert collaborators.recorded_schemas == [
        SchemaFingerprints(family=family, by_branch={"main": {}, "altered": {}}) for family in TemplateFamily
    ]
    assert collaborators.configured == [DISPLAY_LABEL_TRIGGER, HFID_TRIGGER, OTHER_TRIGGER]


async def test_releases_the_family_locks_when_configuring_fails(recording_lock_timeline: LockTimeline) -> None:
    collaborators = RecordingCollaborators(
        timeline=recording_lock_timeline, branch_names=["main"], configure_error=RuntimeError("configure failed")
    )

    with pytest.raises(RuntimeError, match=r"^configure failed$"):
        await _configurator(collaborators).configure_all(other_triggers=[])

    assert [name for name, _ in collaborators.calls] == [
        "load stored schemas",
        "gather template triggers",
        "read automations",
        "record fingerprints",
        "configure triggers",
    ]
    assert recording_lock_timeline.currently_held() == set()
