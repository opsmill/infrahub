from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, replace

import anyio
import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.models import (
    HashableModelDiff,
    SchemaDiff,
    SchemaItemCause,
    SchemaUpdateMigrationInfo,
    SchemaUpdateValidationResult,
)
from infrahub.core.path import SchemaPath
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema.update_coordinator import DirectMigrations, WorkflowMigrations
from infrahub.core.schema_change.application_runner import SchemaChangeApplicationRunner
from infrahub.core.schema_change.candidate import SchemaCandidate
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.recorder import SchemaChangeRecording
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError, MigrationError
from tests.helpers.log import find_logged_events
from tests.unit.core.schema_change.helpers import (
    EXECUTOR_EXECUTE,
    EXECUTOR_ROLLBACK,
    FAILING_STORE_ERROR,
    RECORDED_SCHEMA_CHANGE_ID,
    RECORDED_STEP_ID,
    RECORDER_COMPLETE,
    RECORDER_FAIL,
    RECORDER_START,
    FailingApplicationRecorder,
    FailingCompleteApplicationRecorder,
    FailingSchemaUpdateExecutor,
    FailingStartApplicationRecorder,
    GatedSchemaUpdateExecutor,
    RecordingApplicationRecorder,
    RecordingSchemaUpdateExecutor,
    SchemaApplicationCall,
)

USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
UPDATED_HASH = "f3a1c92e7b4d5068"
RECORD_FAILURE_EVENT = "Could not record the failure of a schema change"
RECORDS_DELETED_EVENT = "The records of the schema change were deleted before its failure could be recorded"
NO_OPERATION_EVENT = "Applying a schema change that has no operation, without recording it"
NO_CAUSE_EVENT = "A migration of the schema change has no recorded cause"
CANCELLED_LOAD_FAILURE_EVENT = "The schema load failed after it was cancelled"
CHANGED_KIND = "TestCar"
MIGRATION_FAILURE = "The migration node.attribute.add failed on 2 nodes"


@dataclass(frozen=True)
class RunInput:
    branch: Branch
    origin_schema: SchemaBranch
    candidate: SchemaCandidate
    at: Timestamp
    context: InfrahubContext


def _build_run_input() -> RunInput:
    operation = SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=CHANGED_KIND,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="color",
        value={"name": "color", "kind": "Text"},
    )
    migration = SchemaUpdateMigrationInfo(
        migration_name="node.attribute.add",
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=CHANGED_KIND, field_name="color"),
    )
    diff = SchemaDiff(changed={CHANGED_KIND: HashableModelDiff(added={"color": None})})
    return RunInput(
        branch=Branch(name="runner-branch"),
        origin_schema=SchemaBranch(cache={}, name="runner-branch"),
        candidate=SchemaCandidate(
            operations=[operation],
            schema=SchemaBranch(cache={}, name="runner-branch"),
            validation=SchemaUpdateValidationResult(diff=diff, migrations=[migration]),
            warnings=[],
        ),
        at=Timestamp(),
        context=InfrahubContext(
            branch=BranchContext(name="runner-branch"),
            account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
        ),
    )


async def _run(runner: SchemaChangeApplicationRunner, run_input: RunInput) -> str:
    return await runner.run(
        branch=run_input.branch,
        origin_schema=run_input.origin_schema,
        candidate=run_input.candidate,
        at=run_input.at,
        user_id=USER_ID,
        source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
        migrations_run=WorkflowMigrations(context=run_input.context),
    )


def _start_call(run_input: RunInput) -> SchemaApplicationCall:
    return SchemaApplicationCall(
        method=RECORDER_START,
        arguments={
            "branch": run_input.branch,
            "operations": run_input.candidate.operations,
            "at": run_input.at,
            "user_id": USER_ID,
            "source": SchemaChangeSource.CORE_SCHEMA_UPDATE,
        },
    )


def _execute_call(run_input: RunInput, step_id: str | None = RECORDED_STEP_ID) -> SchemaApplicationCall:
    validation = run_input.candidate.validation
    return SchemaApplicationCall(
        method=EXECUTOR_EXECUTE,
        arguments={
            "branch": run_input.branch,
            "origin_schema": run_input.origin_schema,
            "rollback_schema": run_input.origin_schema,
            "candidate_schema": run_input.candidate.schema,
            "at": run_input.at,
            "context": run_input.context,
            "diff": validation.diff,
            "migrations": validation.migrations,
            "limit": [CHANGED_KIND],
            "user_id": USER_ID,
            "step_id": step_id,
        },
    )


def _recording(run_input: RunInput) -> SchemaChangeRecording:
    return SchemaChangeRecording(schema_change_id=RECORDED_SCHEMA_CHANGE_ID, step_id=RECORDED_STEP_ID, at=run_input.at)


async def test_run_starts_then_executes_with_the_step_id_then_completes_and_returns_the_hash() -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _build_run_input()

    updated_hash = await _run(runner=runner, run_input=run_input)

    assert updated_hash == UPDATED_HASH
    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_COMPLETE,
            arguments={"recording": _recording(run_input), "branch": run_input.branch, "user_id": USER_ID},
        ),
    ]


async def test_run_with_direct_migrations_executes_without_a_context() -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _build_run_input()

    await runner.run(
        branch=run_input.branch,
        origin_schema=run_input.origin_schema,
        candidate=run_input.candidate,
        at=run_input.at,
        user_id=USER_ID,
        source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
        migrations_run=DirectMigrations(),
    )

    [execute_call] = [call for call in calls if call.method == EXECUTOR_EXECUTE]
    assert execute_call.arguments["context"] is None


@dataclass(frozen=True)
class ExecutorFailureCase:
    name: str
    error: Exception
    expected_message: str
    """The text of the raised error."""

    expected_text: str
    """The text that the failure records."""


EXECUTOR_FAILURE_CASES: list[ExecutorFailureCase] = [
    ExecutorFailureCase(
        name="infrahub_error_gives_its_message",
        error=MigrationError(message=MIGRATION_FAILURE),
        expected_message=MIGRATION_FAILURE,
        expected_text=MIGRATION_FAILURE,
    ),
    ExecutorFailureCase(
        name="other_error_gives_its_text",
        error=RuntimeError("Workflow is not available"),
        expected_message="Workflow is not available",
        expected_text="Workflow is not available",
    ),
    ExecutorFailureCase(
        name="error_without_text_gives_its_type_name",
        error=TimeoutError(),
        expected_message="",
        expected_text="TimeoutError",
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in EXECUTOR_FAILURE_CASES])
async def test_run_records_the_failure_with_the_text_of_the_error_and_raises_the_same_exception(
    test_case: ExecutorFailureCase,
) -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls),
        executor=FailingSchemaUpdateExecutor(calls=calls, error=test_case.error),
    )
    run_input = _build_run_input()

    with pytest.raises(type(test_case.error), match=rf"^{re.escape(test_case.expected_message)}$") as exc_info:
        await _run(runner=runner, run_input=run_input)

    assert exc_info.value is test_case.error
    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_FAIL,
            arguments={"recording": _recording(run_input), "error": test_case.expected_text, "user_id": USER_ID},
        ),
    ]


async def test_run_raises_the_error_of_the_executor_and_logs_when_recording_the_failure_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    error = MigrationError(message=MIGRATION_FAILURE)
    runner = SchemaChangeApplicationRunner(
        recorder=FailingApplicationRecorder(calls=calls), executor=FailingSchemaUpdateExecutor(calls=calls, error=error)
    )
    run_input = _build_run_input()

    with (
        caplog.at_level(logging.ERROR, logger="infrahub"),
        pytest.raises(MigrationError, match=rf"^{re.escape(MIGRATION_FAILURE)}$") as exc_info,
    ):
        await _run(runner=runner, run_input=run_input)

    assert exc_info.value is error
    assert [call.method for call in calls] == [RECORDER_START, EXECUTOR_EXECUTE, RECORDER_FAIL]
    failures = find_logged_events(
        caplog,
        event=RECORD_FAILURE_EVENT,
        schema_change_id=RECORDED_SCHEMA_CHANGE_ID,
        step_id=RECORDED_STEP_ID,
    )
    assert len(failures) == 1
    assert failures[0]["exc_info"]


async def test_run_raises_the_error_of_the_executor_and_warns_without_a_traceback_when_the_records_were_deleted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    error = MigrationError(message=MIGRATION_FAILURE)
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls, stored=False),
        executor=FailingSchemaUpdateExecutor(calls=calls, error=error),
    )
    run_input = _build_run_input()

    with (
        caplog.at_level(logging.WARNING, logger="infrahub"),
        pytest.raises(MigrationError, match=rf"^{re.escape(MIGRATION_FAILURE)}$") as exc_info,
    ):
        await _run(runner=runner, run_input=run_input)

    assert exc_info.value is error
    assert [call.method for call in calls] == [RECORDER_START, EXECUTOR_EXECUTE, RECORDER_FAIL]
    assert find_logged_events(caplog, event=RECORD_FAILURE_EVENT) == []
    warnings = find_logged_events(
        caplog,
        event=RECORDS_DELETED_EVENT,
        schema_change_id=RECORDED_SCHEMA_CHANGE_ID,
        step_id=RECORDED_STEP_ID,
    )
    assert len(warnings) == 1
    assert "exc_info" not in warnings[0]


async def test_run_records_the_failure_and_raises_when_recording_the_application_fails_in_the_final_step() -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=FailingCompleteApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _build_run_input()

    with pytest.raises(DatabaseError, match=rf"^{FAILING_STORE_ERROR}$"):
        await _run(runner=runner, run_input=run_input)

    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_COMPLETE,
            arguments={"recording": _recording(run_input), "branch": run_input.branch, "user_id": USER_ID},
        ),
        SchemaApplicationCall(method=EXECUTOR_ROLLBACK, arguments={}),
        SchemaApplicationCall(
            method=RECORDER_FAIL,
            arguments={"recording": _recording(run_input), "error": FAILING_STORE_ERROR, "user_id": USER_ID},
        ),
    ]


@dataclass(frozen=True)
class CancellationCase:
    name: str
    cancellations: int


CANCELLATION_CASES: list[CancellationCase] = [
    CancellationCase(name="cancelled_once", cancellations=1),
    CancellationCase(name="cancelled_again_during_the_update", cancellations=2),
]


async def _cancel_during_the_update(
    runner: SchemaChangeApplicationRunner, executor: GatedSchemaUpdateExecutor, run_input: RunInput, cancellations: int
) -> asyncio.Task[str]:
    load = asyncio.create_task(_run(runner=runner, run_input=run_input))
    await executor.started.wait()
    for _ in range(cancellations):
        load.cancel()
        await asyncio.sleep(0)
    executor.released.set()
    return load


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in CANCELLATION_CASES])
async def test_run_finishes_the_update_and_records_it_applied_then_raises_the_cancellation_when_the_load_is_cancelled(
    test_case: CancellationCase,
) -> None:
    calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH)
    runner = SchemaChangeApplicationRunner(recorder=RecordingApplicationRecorder(calls=calls), executor=executor)
    run_input = _build_run_input()

    load = await _cancel_during_the_update(
        runner=runner, executor=executor, run_input=run_input, cancellations=test_case.cancellations
    )

    with pytest.raises(asyncio.CancelledError, match=r"^$"):
        await load
    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_COMPLETE,
            arguments={"recording": _recording(run_input), "branch": run_input.branch, "user_id": USER_ID},
        ),
    ]


async def test_run_finishes_the_update_and_records_it_applied_when_an_anyio_cancel_scope_cancels_the_load() -> None:
    calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH)
    runner = SchemaChangeApplicationRunner(recorder=RecordingApplicationRecorder(calls=calls), executor=executor)
    run_input = _build_run_input()

    async with anyio.create_task_group() as task_group:
        task_group.start_soon(_run, runner, run_input)
        await executor.started.wait()
        task_group.cancel_scope.cancel()
        executor.released.set()

    assert task_group.cancel_scope.cancelled_caught
    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_COMPLETE,
            arguments={"recording": _recording(run_input), "branch": run_input.branch, "user_id": USER_ID},
        ),
    ]


async def test_run_records_the_failure_of_the_update_and_logs_it_then_raises_the_cancellation_when_the_load_is_cancelled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    executor = GatedSchemaUpdateExecutor(
        calls=calls, updated_hash=UPDATED_HASH, error=MigrationError(message=MIGRATION_FAILURE)
    )
    runner = SchemaChangeApplicationRunner(recorder=RecordingApplicationRecorder(calls=calls), executor=executor)
    run_input = _build_run_input()

    with caplog.at_level(logging.ERROR, logger="infrahub"):
        load = await _cancel_during_the_update(runner=runner, executor=executor, run_input=run_input, cancellations=1)
        with pytest.raises(asyncio.CancelledError, match=r"^$"):
            await load

    assert calls == [
        _start_call(run_input),
        _execute_call(run_input),
        SchemaApplicationCall(
            method=RECORDER_FAIL,
            arguments={"recording": _recording(run_input), "error": MIGRATION_FAILURE, "user_id": USER_ID},
        ),
    ]
    failures = find_logged_events(
        caplog,
        event=CANCELLED_LOAD_FAILURE_EVENT,
        schema_change_id=RECORDED_SCHEMA_CHANGE_ID,
        step_id=RECORDED_STEP_ID,
    )
    assert len(failures) == 1
    assert failures[0]["exc_info"]


async def test_run_applies_a_candidate_without_operations_without_recording_it_and_logs_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _build_run_input()
    run_input = replace(run_input, candidate=replace(run_input.candidate, operations=[]))

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        updated_hash = await _run(runner=runner, run_input=run_input)

    assert updated_hash == UPDATED_HASH
    assert calls == [_execute_call(run_input, step_id=None)]
    warnings = find_logged_events(caplog, event=NO_OPERATION_EVENT, branch=run_input.branch.name)
    assert len(warnings) == 1
    assert find_logged_events(caplog, event=NO_CAUSE_EVENT) == []


def _with_migrations(run_input: RunInput, migrations: list[SchemaUpdateMigrationInfo]) -> RunInput:
    validation = SchemaUpdateValidationResult(diff=run_input.candidate.validation.diff, migrations=migrations)
    return replace(run_input, candidate=replace(run_input.candidate, validation=validation))


def _no_cause_warnings(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str, str, str]]:
    return [
        (event["branch"], event["schema_change_id"], event["migration_name"], event["schema_path"])
        for event in find_logged_events(caplog, event=NO_CAUSE_EVENT)
    ]


MIGRATIONS_WITH_AND_WITHOUT_CAUSE = [
    SchemaUpdateMigrationInfo(
        migration_name="node.attribute.add",
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=CHANGED_KIND, field_name="color"),
        causes=[SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED)],
    ),
    SchemaUpdateMigrationInfo(
        migration_name="attribute.unique.update",
        path=SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind=CHANGED_KIND, field_name="name", property_name="unique"
        ),
    ),
    SchemaUpdateMigrationInfo(
        migration_name="node.uniqueness_constraints.update",
        path=SchemaPath(
            path_type=SchemaPathType.NODE, schema_kind=CHANGED_KIND, property_name="uniqueness_constraints"
        ),
        causes=[SchemaItemCause(operation_position=0, cause=SchemaOperationCause.DERIVED)],
    ),
    SchemaUpdateMigrationInfo(
        migration_name="node.generate_profile.update",
        path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=CHANGED_KIND, property_name="generate_profile"),
    ),
]


async def test_run_warns_for_each_migration_without_a_cause_with_the_branch_the_schema_change_and_the_schema_path(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=RecordingApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _with_migrations(run_input=_build_run_input(), migrations=MIGRATIONS_WITH_AND_WITHOUT_CAUSE)

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        await _run(runner=runner, run_input=run_input)

    assert [call.method for call in calls] == [RECORDER_START, EXECUTOR_EXECUTE, RECORDER_COMPLETE]
    assert _no_cause_warnings(caplog) == [
        ("runner-branch", RECORDED_SCHEMA_CHANGE_ID, "attribute.unique.update", "schema/TestCar/name/unique"),
        ("runner-branch", RECORDED_SCHEMA_CHANGE_ID, "node.generate_profile.update", "schema/TestCar"),
    ]


async def test_run_logs_no_warning_for_a_migration_without_a_cause_when_the_schema_change_cannot_be_recorded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[SchemaApplicationCall] = []
    runner = SchemaChangeApplicationRunner(
        recorder=FailingStartApplicationRecorder(calls=calls),
        executor=RecordingSchemaUpdateExecutor(calls=calls, updated_hash=UPDATED_HASH),
    )
    run_input = _with_migrations(run_input=_build_run_input(), migrations=MIGRATIONS_WITH_AND_WITHOUT_CAUSE)

    with (
        caplog.at_level(logging.WARNING, logger="infrahub"),
        pytest.raises(DatabaseError, match=rf"^{FAILING_STORE_ERROR}$"),
    ):
        await _run(runner=runner, run_input=run_input)

    assert [call.method for call in calls] == [RECORDER_START]
    assert _no_cause_warnings(caplog) == []
