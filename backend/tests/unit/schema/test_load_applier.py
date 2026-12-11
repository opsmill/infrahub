from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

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
from infrahub.events.schema_action import SchemaUpdatedEvent
from infrahub.exceptions import MigrationError
from infrahub.schema.load_applier import SchemaLoadApplier
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.log import find_logged_events
from tests.unit.core.schema_change.helpers import (
    RECORDER_COMPLETE,
    RECORDER_FAIL,
    GatedSchemaUpdateExecutor,
    RecordingApplicationRecorder,
    SchemaApplicationCall,
)

BRANCH_NAME = "load-branch"
ACCOUNT_ID = "6f2b8c1e-3d4a-4b5c-9e7f-0a1b2c3d4e5f"
REQUEST_ID = "request-1"
UPDATED_HASH = "c41d7e90a2b3f568"
CHANGED_KIND = "TestCar"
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
        branch_registry=branch_registry,
        schema_hash_refresher=refresher,
        event_service=events,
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


async def _apply(setup: LoadSetup) -> str:
    return await setup.applier.apply(
        branch=setup.branch,
        origin_schema=SchemaBranch(cache={}, name=BRANCH_NAME),
        candidate=setup.candidate,
        account_id=ACCOUNT_ID,
        context=InfrahubContext(
            branch=BranchContext(name=BRANCH_NAME),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=ACCOUNT_ID),
        ),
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
