from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from prefect.events.schemas.automations import Automation, EventTrigger, Posture
from prefect.events.schemas.events import ResourceSpecification

from infrahub.core.template_fingerprint.constants import PENDING_FINGERPRINT
from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    InsertMissingResult,
    RecordedFingerprint,
    SchemaFingerprints,
    TemplateFamily,
)
from infrahub.core.template_fingerprint.refresher import TemplateFingerprintRefresher
from infrahub.events.models import EventBranchContext, EventContext
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.models import TriggerSetupReport
from infrahub.trigger.placeholder_fingerprint_recorder import (
    PlaceholderAutomationParser,
    PlaceholderFingerprintRecorder,
)
from infrahub.trigger.template_family_reconciler import TemplateFamilyReconciler
from infrahub.workflows.catalogue import TRIGGER_UPDATE_DISPLAY_LABELS
from tests.adapters.template_fingerprint_store import InMemoryFingerprintStore
from tests.adapters.workflow import FailingWorkflow, WorkflowRecorder

MAIN = "main"
BRANCH = "feature"
OWNER = "TestingFpOwner"
DEVICE = "TestingFpDevice"
MAIN_SCHEMA = {OWNER: "owner-v1", DEVICE: "device-v1"}


# The component does not depend on the family, so one family covers it.
FAMILY = TemplateFamily.DISPLAY_LABEL_JINJA2
WORKFLOW = TRIGGER_UPDATE_DISPLAY_LABELS


class FamilyLock:
    """Record whether the family lock is held."""

    def __init__(self) -> None:
        self.held = False

    async def __aenter__(self) -> None:
        self.held = True

    async def __aexit__(self, *exc_info: object) -> None:
        self.held = False


class LockCheckingStore(InMemoryFingerprintStore):
    """Record, for every write, whether the family lock was held."""

    def __init__(self, records: list[RecordedFingerprint], lock: FamilyLock) -> None:
        super().__init__(records=records)
        self._lock = lock
        self.writes_under_lock: list[bool] = []

    async def upsert(self, records: list[RecordedFingerprint]) -> tuple[str, ...]:
        self.writes_under_lock.append(self._lock.held)
        return await super().upsert(records=records)

    async def insert_missing(self, records: list[RecordedFingerprint]) -> InsertMissingResult:
        self.writes_under_lock.append(self._lock.held)
        return await super().insert_missing(records=records)

    async def delete(self, keys: list[FingerprintKey]) -> None:
        self.writes_under_lock.append(self._lock.held)
        await super().delete(keys=keys)


@dataclass
class PlaceholderTriggerSource:
    """Hold the given automations, delete them on setup, and record whether the lock was held."""

    lock: FamilyLock
    live: list[Automation] = field(default_factory=list)
    configured_under_lock: list[bool] = field(default_factory=list)
    refuse_setup: bool = False

    async def existing(self) -> list[Automation]:
        return list(self.live)

    async def configure(self) -> TriggerSetupReport:
        self.configured_under_lock.append(self.lock.held)
        if self.refuse_setup:
            raise RuntimeError("automation setup refused")
        deleted, self.live = self.live, []
        return TriggerSetupReport(deleted=deleted)


@dataclass
class SchemaSource:
    """Return the given fingerprints of the branches in scope."""

    by_branch: dict[str, dict[str, str]]

    def collect(self, family: TemplateFamily) -> SchemaFingerprints:
        return SchemaFingerprints(
            family=family, by_branch={name: dict(kinds) for name, kinds in self.by_branch.items()}
        )


class ReconcilerHarness:
    """One family reconciliation on in-memory records, starting with one record per kind of every branch in scope."""

    def __init__(self, by_branch: dict[str, dict[str, str]], recorded_branches: list[str]) -> None:
        self.lock = FamilyLock()
        self.schema = SchemaSource(by_branch=by_branch)
        self.store = LockCheckingStore(
            records=[
                record
                for record in self.schema.collect(family=FAMILY).as_records()
                if record.key.branch in recorded_branches
            ],
            lock=self.lock,
        )
        self.triggers = PlaceholderTriggerSource(lock=self.lock)

    def record(self, branch: str, kind: str, fingerprint: str) -> None:
        self.store.records[FingerprintKey(family=FAMILY, branch=branch, kind=kind)] = fingerprint

    def recorded(self) -> dict[tuple[str, str], str]:
        return self.store.by_key(family=FAMILY)

    async def reconcile(self, workflow: WorkflowRecorder, branch_name: str, branch_deleted: bool = False) -> None:
        reconciler = TemplateFamilyReconciler(
            family=FAMILY,
            default_branch=MAIN,
            lock=self.lock,
            triggers=self.triggers,
            schema=self.schema,
            records=self.store,
            placeholder_recorder=PlaceholderFingerprintRecorder(
                repository=self.store, parser=PlaceholderAutomationParser()
            ),
            refresher=TemplateFingerprintRefresher(
                repository=self.store, workflow=workflow, recompute_workflow=WORKFLOW
            ),
        )
        await reconciler.reconcile(branch_name=branch_name, branch_deleted=branch_deleted, context=context(branch_name))

    def submitted(self, workflow: WorkflowRecorder) -> list[tuple[str, str]]:
        return sorted(
            (call["parameters"]["branch_name"], call["parameters"]["kind"])
            for call in workflow.get_submit_calls_for(WORKFLOW)
        )


def context(branch_name: str) -> EventContext:
    return EventContext(branch=EventBranchContext(name=branch_name), account_id="")


def placeholder(family: TemplateFamily, branch: str, kind: str, fingerprint: str) -> Automation:
    """Return an automation shaped as the placeholder an earlier release created for one kind."""
    return Automation(
        id=uuid4(),
        name=f"{family.value}::{branch}::{kind}::by::{kind}",
        description=f"Automation for Trigger {kind}::by::{kind} of type {family.value} (v1.12.0) | hash:{fingerprint}",
        enabled=True,
        trigger=EventTrigger(
            expect={"infrahub.node.updated"},
            match=ResourceSpecification({"infrahub.node.kind": kind}),
            match_related=[
                ResourceSpecification(
                    {
                        "prefect.resource.role": [
                            "infrahub.node.attribute_update",
                            "infrahub.node.relationship_update",
                        ],
                        "infrahub.field.name": [TRIGGER_PLACEHOLDER_FIELD],
                    }
                ),
            ],
            posture=Posture.Reactive,
        ),
        actions=[],
    )


async def test_deleted_branch_event_submits_and_records_nothing() -> None:
    harness = ReconcilerHarness(
        by_branch={MAIN: MAIN_SCHEMA, BRANCH: {**MAIN_SCHEMA, OWNER: "owner-b"}},
        recorded_branches=[MAIN],
    )
    before = harness.recorded()
    workflow = WorkflowRecorder()

    await harness.reconcile(workflow=workflow, branch_name=BRANCH, branch_deleted=True)

    assert workflow.submit_calls == []
    assert harness.recorded() == before


async def test_failed_submission_keeps_record_and_next_run_submits_again() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[MAIN])
    harness.record(branch=MAIN, kind=OWNER, fingerprint="older-template")
    failing = FailingWorkflow(failing=WORKFLOW)

    with pytest.raises(RuntimeError, match=r"^submission refused$"):
        await harness.reconcile(workflow=failing, branch_name=MAIN)

    assert harness.submitted(failing) == [(MAIN, OWNER)]
    assert harness.recorded()[MAIN, OWNER] == "older-template"

    workflow = WorkflowRecorder()
    await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert harness.submitted(workflow) == [(MAIN, OWNER)]
    assert harness.recorded()[MAIN, OWNER] == "owner-v1"


async def test_placeholder_is_recorded_before_the_plan() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[])
    harness.record(branch=MAIN, kind=DEVICE, fingerprint="device-v1")
    harness.triggers.live = [placeholder(family=FAMILY, branch=MAIN, kind=OWNER, fingerprint="owner-v1")]
    workflow = WorkflowRecorder()

    await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert workflow.submit_calls == []
    assert harness.recorded() == {(MAIN, OWNER): "owner-v1", (MAIN, DEVICE): "device-v1"}


async def test_placeholder_is_recorded_before_the_automation_setup() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[])
    harness.record(branch=MAIN, kind=DEVICE, fingerprint="device-v1")
    harness.triggers.live = [placeholder(family=FAMILY, branch=MAIN, kind=OWNER, fingerprint="owner-v1")]
    harness.triggers.refuse_setup = True
    workflow = WorkflowRecorder()

    with pytest.raises(RuntimeError, match=r"^automation setup refused$"):
        await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert workflow.submit_calls == []
    assert harness.recorded() == {(MAIN, OWNER): "owner-v1", (MAIN, DEVICE): "device-v1"}


async def test_kind_without_record_is_pending_before_the_automation_setup() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[])
    harness.record(branch=MAIN, kind=DEVICE, fingerprint="device-v0")
    harness.triggers.refuse_setup = True
    workflow = WorkflowRecorder()

    with pytest.raises(RuntimeError, match=r"^automation setup refused$"):
        await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert workflow.submit_calls == []
    assert harness.recorded() == {(MAIN, OWNER): PENDING_FINGERPRINT, (MAIN, DEVICE): "device-v0"}


async def test_every_step_runs_under_the_family_lock() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[])
    harness.record(branch=MAIN, kind="TestingFpGone", fingerprint="gone")
    harness.triggers.live = [placeholder(family=FAMILY, branch=MAIN, kind=OWNER, fingerprint="owner-v0")]
    workflow = WorkflowRecorder()

    await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert harness.triggers.configured_under_lock == [True]
    assert harness.store.writes_under_lock == [True, True, True, True]
    assert harness.lock.held is False


async def test_failed_submission_for_a_kind_without_record_is_submitted_again_after_an_upgrade() -> None:
    harness = ReconcilerHarness(by_branch={MAIN: MAIN_SCHEMA}, recorded_branches=[])
    harness.record(branch=MAIN, kind=DEVICE, fingerprint="device-v1")
    failing = FailingWorkflow(failing=WORKFLOW)

    with pytest.raises(RuntimeError, match=r"^submission refused$"):
        await harness.reconcile(workflow=failing, branch_name=MAIN)

    own_peer = placeholder(family=FAMILY, branch=MAIN, kind=OWNER, fingerprint="owner-v1")
    upgrade_recorder = PlaceholderFingerprintRecorder(repository=harness.store, parser=PlaceholderAutomationParser())
    assert (
        await upgrade_recorder.record_missing(automations=[own_peer], schemas=[harness.schema.collect(family=FAMILY)])
        == 0
    )
    assert harness.recorded()[MAIN, OWNER] == PENDING_FINGERPRINT

    workflow = WorkflowRecorder()
    await harness.reconcile(workflow=workflow, branch_name=MAIN)

    assert harness.submitted(workflow) == [(MAIN, OWNER)]
    assert harness.recorded()[MAIN, OWNER] == "owner-v1"
