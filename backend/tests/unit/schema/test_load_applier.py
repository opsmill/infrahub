from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from uuid import UUID

import anyio
import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.models import HashableModelDiff, SchemaBranchHash, SchemaDiff, SchemaUpdateValidationResult
from infrahub.core.registry import Registry
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema.update_coordinator import DirectMigrations
from infrahub.core.schema_change.application_runner import SchemaChangeApplicationRunner
from infrahub.core.schema_change.candidate import SchemaCandidate
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.events.models import EventMeta
from infrahub.events.schema_action import SchemaUpdatedEvent
from infrahub.events.schema_change_action import SchemaChangeAppliedEvent
from infrahub.exceptions import MigrationError
from infrahub.schema.load_applier import SchemaChangeAppliedNotifier, SchemaLoadApplier, SchemaUpdateNotifier
from tests.adapters.event import FailingInfrahubEvent, MemoryInfrahubEvent
from tests.helpers.log import find_logged_events
from tests.unit.core.schema_change.helpers import (
    RECORDER_COMPLETE,
    RECORDER_FAIL,
    GatedSchemaUpdateExecutor,
    RecordingApplicationRecorder,
    SchemaApplicationCall,
)
from tests.unit.schema.helpers import REFRESH_SCHEMA_HASH, JournalingEventService, JournalingSchemaHashRefresher

BRANCH_NAME = "load-branch"
BRANCH_UUID = UUID("3b1f0c52-9d2e-4c61-8a47-5e0d9b7c1a20")
ACCOUNT_ID = "6f2b8c1e-3d4a-4b5c-9e7f-0a1b2c3d4e5f"
REQUEST_ID = "request-1"
UPDATED_HASH = "c41d7e90a2b3f568"
CHANGED_KIND = "TestCar"
SCHEMA_CHANGE_ID = "18b6a0a2-5c7d-4d0f-9a35-1f2f1f0f7a11"
MIGRATION_FAILURE = "The migration node.attribute.add failed on 2 nodes"
CANCELLED_REQUEST_FAILURE_EVENT = "The schema load failed after its request was cancelled"


class RecordingSchemaHashRefresher:
    def __init__(self) -> None:
        self.refreshed: list[list[str] | None] = []

    async def refresh_schema_hash(self, branches: list[str] | None = None) -> None:
        self.refreshed.append(branches)


@dataclass
class LoadSetup:
    branch: Branch
    cached_branch: Branch
    branch_registry: Registry
    calls: list[SchemaApplicationCall]
    executor: GatedSchemaUpdateExecutor
    refresher: RecordingSchemaHashRefresher
    events: MemoryInfrahubEvent
    applier: SchemaLoadApplier
    candidate: SchemaCandidate


def _setup(error: Exception | None = None) -> LoadSetup:
    branch = Branch(name=BRANCH_NAME, schema_hash=SchemaBranchHash(main=UPDATED_HASH))
    cached_branch = Branch(name=BRANCH_NAME)
    branch_registry = Registry(branch={BRANCH_NAME: cached_branch})
    calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH, error=error)
    refresher = RecordingSchemaHashRefresher()
    events = MemoryInfrahubEvent()
    candidate = SchemaCandidate(
        operations=[
            SchemaOperation(
                operation_type=SchemaOperationType.ELEMENT_ADD,
                kind=CHANGED_KIND,
                section=SchemaOperationSection.ATTRIBUTES,
                element_name="color",
                value={"name": "color", "kind": "Text"},
            )
        ],
        schema=SchemaBranch(cache={}, name=BRANCH_NAME),
        validation=SchemaUpdateValidationResult(
            diff=SchemaDiff(changed={CHANGED_KIND: HashableModelDiff(added={"color": None})})
        ),
        warnings=[],
    )
    applier = SchemaLoadApplier(
        runner=SchemaChangeApplicationRunner(recorder=RecordingApplicationRecorder(calls=calls), executor=executor),
        notifier=SchemaUpdateNotifier(
            branch_registry=branch_registry, schema_hash_refresher=refresher, event_service=events
        ),
    )
    return LoadSetup(
        branch=branch,
        cached_branch=cached_branch,
        branch_registry=branch_registry,
        calls=calls,
        executor=executor,
        refresher=refresher,
        events=events,
        applier=applier,
        candidate=candidate,
    )


def _context() -> InfrahubContext:
    return InfrahubContext(
        branch=BranchContext(name=BRANCH_NAME),
        account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=ACCOUNT_ID),
    )


async def _apply(setup: LoadSetup) -> str:
    return await setup.applier.apply(
        branch=setup.branch,
        origin_schema=SchemaBranch(cache={}, name=BRANCH_NAME),
        candidate=setup.candidate,
        account_id=ACCOUNT_ID,
        context=_context(),
        request_id=REQUEST_ID,
        migrations_run=DirectMigrations(),
    )


def _assert_load_announced(setup: LoadSetup) -> None:
    assert [call.method for call in setup.calls if call.method in {RECORDER_COMPLETE, RECORDER_FAIL}] == [
        RECORDER_COMPLETE
    ]
    assert list(setup.branch_registry.branch) == [BRANCH_NAME]
    assert setup.branch_registry.branch[BRANCH_NAME] is setup.branch
    assert setup.refresher.refreshed == [[BRANCH_NAME]]
    assert len(setup.events.events) == 1
    event = setup.events.events[0]
    assert isinstance(event, SchemaUpdatedEvent)
    assert (event.branch_name, event.schema_hash, event.meta.request_id, event.meta.account_id) == (
        BRANCH_NAME,
        UPDATED_HASH,
        REQUEST_ID,
        ACCOUNT_ID,
    )
    assert (event.meta.parent, event.meta.level, event.meta.ancestors) == (None, 0, [])
    assert event.changed_elements is not None
    assert event.changed_elements.changed_fields == {CHANGED_KIND: ["color"]}


async def test_apply_returns_the_hash_and_refreshes_the_cached_branch_and_the_schema_hash_and_sends_the_event() -> None:
    setup = _setup()
    setup.executor.released.set()

    assert await _apply(setup) == UPDATED_HASH
    _assert_load_announced(setup)


async def test_a_load_cancelled_during_the_update_still_refreshes_and_sends_the_event_then_raises_the_cancellation() -> (
    None
):
    setup = _setup()
    load = asyncio.create_task(_apply(setup))
    await setup.executor.started.wait()
    load.cancel()
    await asyncio.sleep(0)
    setup.executor.released.set()

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await load
    _assert_load_announced(setup)


async def test_a_load_that_an_anyio_cancel_scope_cancels_during_the_update_still_refreshes_and_sends_the_event() -> (
    None
):
    setup = _setup()

    async with anyio.create_task_group() as task_group:
        task_group.start_soon(_apply, setup)
        await setup.executor.started.wait()
        task_group.cancel_scope.cancel()
        setup.executor.released.set()

    assert task_group.cancel_scope.cancelled_caught
    _assert_load_announced(setup)


async def test_a_load_cancelled_during_an_update_that_fails_sends_no_event_and_logs_the_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = _setup(error=MigrationError(message=MIGRATION_FAILURE))

    with caplog.at_level(logging.ERROR, logger="infrahub"):
        load = asyncio.create_task(_apply(setup))
        await setup.executor.started.wait()
        load.cancel()
        await asyncio.sleep(0)
        setup.executor.released.set()
        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await load

    assert [call.method for call in setup.calls if call.method in {RECORDER_COMPLETE, RECORDER_FAIL}] == [RECORDER_FAIL]
    assert list(setup.branch_registry.branch) == [BRANCH_NAME]
    assert setup.branch_registry.branch[BRANCH_NAME] is setup.cached_branch
    assert setup.refresher.refreshed == []
    assert setup.events.events == []
    failures = find_logged_events(caplog, event=CANCELLED_REQUEST_FAILURE_EVENT, branch=BRANCH_NAME)
    assert len(failures) == 1
    assert failures[0]["exc_info"]


async def test_notifier_given_the_meta_of_a_parent_event_sends_the_schema_update_as_the_child_of_that_event() -> None:
    branch = Branch(name=BRANCH_NAME, schema_hash=SchemaBranchHash(main=UPDATED_HASH))
    cached_branch = Branch(name=BRANCH_NAME)
    branch_registry = Registry(branch={BRANCH_NAME: cached_branch})
    refresher = RecordingSchemaHashRefresher()
    events = MemoryInfrahubEvent()
    notifier = SchemaUpdateNotifier(
        branch_registry=branch_registry, schema_hash_refresher=refresher, event_service=events
    )
    parent = SchemaChangeAppliedEvent(
        meta=EventMeta(
            branch=branch, account_id=ACCOUNT_ID, request_id=REQUEST_ID, context=_context().to_event_context()
        ),
        branch_name=BRANCH_NAME,
        schema_change_id=SCHEMA_CHANGE_ID,
        version=4,
        schema_hash=UPDATED_HASH,
    )

    await notifier.notify(
        branch=branch,
        diff=SchemaDiff(changed={CHANGED_KIND: HashableModelDiff(added={"color": None})}),
        meta=EventMeta.from_parent(parent=parent),
    )

    assert branch_registry.branch[BRANCH_NAME] is branch
    assert refresher.refreshed == [[BRANCH_NAME]]
    (event,) = events.events
    assert isinstance(event, SchemaUpdatedEvent)
    assert (event.branch_name, event.schema_hash) == (BRANCH_NAME, UPDATED_HASH)
    assert (event.meta.parent, event.meta.level, event.meta.account_id) == (parent.meta.id, 1, ACCOUNT_ID)
    assert [(ancestor.id, ancestor.name) for ancestor in event.meta.ancestors] == [
        (parent.get_id(), "infrahub.schema_change.applied")
    ]
    assert parent.meta.has_children is True


async def test_applied_notifier_refreshes_the_worker_then_sends_the_applied_event_then_the_schema_update_as_its_child() -> (
    None
):
    branch = Branch(name=BRANCH_NAME, uuid=BRANCH_UUID, schema_hash=SchemaBranchHash(main=UPDATED_HASH))
    branch_registry = Registry(branch={BRANCH_NAME: Branch(name=BRANCH_NAME)})
    journal: list[str] = []
    refresher = JournalingSchemaHashRefresher(journal=journal)
    events = JournalingEventService(journal=journal)
    notifier = SchemaChangeAppliedNotifier(
        schema_update_notifier=SchemaUpdateNotifier(
            branch_registry=branch_registry, schema_hash_refresher=refresher, event_service=events
        ),
        event_service=events,
    )

    await notifier.announce_applied(
        branch=branch,
        schema_change_id=SCHEMA_CHANGE_ID,
        version=4,
        diff=SchemaDiff(changed={CHANGED_KIND: HashableModelDiff(added={"color": None})}),
        context=_context(),
    )

    assert journal == [REFRESH_SCHEMA_HASH, "infrahub.schema_change.applied", "infrahub.schema.updated"]
    assert branch_registry.branch[BRANCH_NAME] is branch
    assert refresher.refreshed == [[BRANCH_NAME]]
    applied, updated = events.events
    assert isinstance(applied, SchemaChangeAppliedEvent)
    assert isinstance(updated, SchemaUpdatedEvent)
    assert applied.get_payload() == {
        "branch_name": BRANCH_NAME,
        "schema_change_id": SCHEMA_CHANGE_ID,
        "version": 4,
        "schema_hash": UPDATED_HASH,
    }
    assert (applied.meta.context.account_id, applied.meta.context.branch.name, applied.meta.has_children) == (
        ACCOUNT_ID,
        BRANCH_NAME,
        True,
    )
    assert (updated.branch_name, updated.schema_hash) == (BRANCH_NAME, UPDATED_HASH)
    assert (updated.meta.parent, updated.meta.level, updated.meta.context.account_id) == (
        applied.meta.id,
        1,
        ACCOUNT_ID,
    )
    assert [(ancestor.id, ancestor.name) for ancestor in updated.meta.ancestors] == [
        (applied.get_id(), "infrahub.schema_change.applied")
    ]


async def test_applied_notifier_whose_applied_event_cannot_be_sent_logs_it_and_still_sends_the_schema_update(
    caplog: pytest.LogCaptureFixture,
) -> None:
    branch = Branch(name=BRANCH_NAME, uuid=BRANCH_UUID, schema_hash=SchemaBranchHash(main=UPDATED_HASH))
    branch_registry = Registry(branch={BRANCH_NAME: Branch(name=BRANCH_NAME)})
    refresher = RecordingSchemaHashRefresher()
    events = FailingInfrahubEvent(failing_kind=SchemaChangeAppliedEvent)
    notifier = SchemaChangeAppliedNotifier(
        schema_update_notifier=SchemaUpdateNotifier(
            branch_registry=branch_registry, schema_hash_refresher=refresher, event_service=events
        ),
        event_service=events,
    )

    with caplog.at_level(logging.ERROR, logger="infrahub"):
        await notifier.announce_applied(
            branch=branch,
            schema_change_id=SCHEMA_CHANGE_ID,
            version=4,
            diff=SchemaDiff(changed={CHANGED_KIND: HashableModelDiff(added={"color": None})}),
            context=_context(),
        )

    assert refresher.refreshed == [[BRANCH_NAME]]
    (updated,) = events.events
    assert isinstance(updated, SchemaUpdatedEvent)
    assert (updated.branch_name, updated.schema_hash) == (BRANCH_NAME, UPDATED_HASH)
    failures = find_logged_events(
        caplog, event="schema_change_applied_event_not_sent", branch=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID
    )
    assert len(failures) == 1
    assert failures[0]["exc_info"]
