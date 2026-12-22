from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations.schema.models import SchemaMigrationPathResponseData
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.application_migration_recorder import ApplicationMigrationRecorder
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_migration_recorder, build_schema_change_repository
from infrahub.exceptions import DatabaseError, SchemaChangeStepNotRunningError
from tests.helpers.log import find_logged_events
from tests.unit.core.schema_change.helpers import (
    FAILING_STORE_ERROR,
    GET_STEP_STATUS,
    SET_MIGRATION_RECORDS_STATUS,
    FakeMigrationRecordStore,
    MigrationRecordStoreCall,
    TransientFailingDatabase,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

STEP_ID = "18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10"
MIGRATION_ERROR = "Unable to convert the value of 2 nodes"
STARTED_FAILURE_EVENT = "Could not set the migration record of a migration to running"
MIGRATION_FAILURE_EVENT = "Could not update the migration record of a migration"
STEP_NOT_RUNNING_ERROR = (
    rf"^The step {STEP_ID} is no longer running or is not stored, so no further migration of the step runs\. Its "
    r"update ended or was recovered, or its branch was deleted\.$"
)

MIGRATIONS = [
    SchemaUpdateMigrationInfo(
        migration_name="node.attribute.add",
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color"),
    ),
    SchemaUpdateMigrationInfo(
        migration_name="attribute.kind.update",
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="name"),
    ),
]

GET_STEP_STATUS_CALL = MigrationRecordStoreCall(method=GET_STEP_STATUS, arguments={"step_id": STEP_ID})
FAILED_RESULT = SchemaMigrationPathResponseData(
    migration_name=MIGRATIONS[1].migration_name,
    schema_path=MIGRATIONS[1].path,
    nbr_migrations_executed=2,
    errors=[MIGRATION_ERROR],
)


def _status_call(
    status: SchemaChangeMigrationStatus, nbr_migrations_executed: int | None, errors: list[str]
) -> MigrationRecordStoreCall:
    return MigrationRecordStoreCall(
        method=SET_MIGRATION_RECORDS_STATUS,
        arguments={
            "step_id": STEP_ID,
            "positions": [1],
            "status": status,
            "nbr_migrations_executed": nbr_migrations_executed,
            "errors": errors,
        },
    )


async def test_register_on_a_running_step_reads_its_status_and_writes_nothing() -> None:
    store = FakeMigrationRecordStore()
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)

    await recorder.register(migrations=MIGRATIONS)

    assert store.calls == [GET_STEP_STATUS_CALL]


@dataclass(frozen=True)
class EndedStepCase:
    name: str
    step_status: SchemaChangeStepStatus | None


ENDED_STEP_CASES = [
    EndedStepCase(name="failed_after_a_rollback", step_status=SchemaChangeStepStatus.FAILED),
    EndedStepCase(name="applied", step_status=SchemaChangeStepStatus.APPLIED),
    EndedStepCase(name="rolled_back_by_a_merge", step_status=SchemaChangeStepStatus.ROLLED_BACK),
    EndedStepCase(name="deleted_with_its_branch", step_status=None),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in ENDED_STEP_CASES])
async def test_register_on_a_step_that_is_not_running_raises_and_writes_nothing(test_case: EndedStepCase) -> None:
    store = FakeMigrationRecordStore(step_status=test_case.step_status)
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)

    with pytest.raises(SchemaChangeStepNotRunningError, match=STEP_NOT_RUNNING_ERROR):
        await recorder.register(migrations=MIGRATIONS)

    assert store.calls == [GET_STEP_STATUS_CALL]


async def test_register_raises_the_error_of_the_read_of_the_step() -> None:
    store = FakeMigrationRecordStore(failing_methods=frozenset({GET_STEP_STATUS}))
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)

    with pytest.raises(DatabaseError, match=rf"^{FAILING_STORE_ERROR}$"):
        await recorder.register(migrations=MIGRATIONS)


async def test_migration_started_logs_a_failure_to_update_the_record_and_does_not_raise(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeMigrationRecordStore(failing_methods=frozenset({SET_MIGRATION_RECORDS_STATUS}))
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        await recorder.migration_started(position=1)

    assert store.calls == [
        _status_call(status=SchemaChangeMigrationStatus.RUNNING, nbr_migrations_executed=None, errors=[])
    ]
    failures = find_logged_events(caplog, event=STARTED_FAILURE_EVENT, step_id=STEP_ID, position=1)
    assert len(failures) == 1
    assert failures[0]["exc_info"]


async def test_migration_ended_logs_a_failure_to_update_the_record_and_does_not_raise(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FakeMigrationRecordStore(failing_methods=frozenset({SET_MIGRATION_RECORDS_STATUS}))
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        await recorder.migration_ended(position=1, result=FAILED_RESULT)

    assert store.calls == [
        _status_call(status=SchemaChangeMigrationStatus.FAILED, nbr_migrations_executed=2, errors=[MIGRATION_ERROR])
    ]
    failures = find_logged_events(caplog, event=MIGRATION_FAILURE_EVENT, step_id=STEP_ID, position=1)
    assert len(failures) == 1
    assert failures[0]["exc_info"]


@dataclass(frozen=True)
class StatusWriteCase:
    name: str
    write: Callable[[ApplicationMigrationRecorder], Awaitable[None]]
    expected_call: MigrationRecordStoreCall


STATUS_WRITE_CASES = [
    StatusWriteCase(
        name="start_of_a_migration",
        write=lambda recorder: recorder.migration_started(position=1),
        expected_call=_status_call(status=SchemaChangeMigrationStatus.RUNNING, nbr_migrations_executed=None, errors=[]),
    ),
    StatusWriteCase(
        name="end_of_a_migration",
        write=lambda recorder: recorder.migration_ended(position=1, result=FAILED_RESULT),
        expected_call=_status_call(
            status=SchemaChangeMigrationStatus.FAILED, nbr_migrations_executed=2, errors=[MIGRATION_ERROR]
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STATUS_WRITE_CASES])
async def test_a_status_write_after_the_step_ended_raises(test_case: StatusWriteCase) -> None:
    store = FakeMigrationRecordStore()
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)
    await recorder.register(migrations=MIGRATIONS)
    store.step_status = SchemaChangeStepStatus.FAILED

    with pytest.raises(SchemaChangeStepNotRunningError, match=STEP_NOT_RUNNING_ERROR):
        await test_case.write(recorder)

    assert store.calls == [GET_STEP_STATUS_CALL, test_case.expected_call]


STATUS_QUERY_NAME = "schema-change-migration-status-update"


@dataclass(frozen=True)
class MigrationEndedCase:
    name: str
    errors: list[str]
    expected_status: SchemaChangeMigrationStatus


MIGRATION_ENDED_CASES = [
    MigrationEndedCase(
        name="without_errors_sets_applied", errors=[], expected_status=SchemaChangeMigrationStatus.APPLIED
    ),
    MigrationEndedCase(
        name="with_errors_sets_failed", errors=[MIGRATION_ERROR], expected_status=SchemaChangeMigrationStatus.FAILED
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in MIGRATION_ENDED_CASES])
async def test_migration_ended_sets_the_status_from_the_errors_of_the_result(test_case: MigrationEndedCase) -> None:
    store = FakeMigrationRecordStore()
    recorder = ApplicationMigrationRecorder(store=store, step_id=STEP_ID)
    result = SchemaMigrationPathResponseData(
        migration_name=MIGRATIONS[1].migration_name,
        schema_path=MIGRATIONS[1].path,
        nbr_migrations_executed=0,
        errors=test_case.errors,
    )

    await recorder.migration_ended(position=1, result=result)

    assert store.calls == [
        _status_call(status=test_case.expected_status, nbr_migrations_executed=0, errors=test_case.errors)
    ]


async def test_recorder_without_application_writes_nothing() -> None:
    db = TransientFailingDatabase(failing_query_name=STATUS_QUERY_NAME, nbr_failures=0)
    recorder = build_migration_recorder(db=db, step_id=None)
    result = SchemaMigrationPathResponseData(
        migration_name=MIGRATIONS[0].migration_name, schema_path=MIGRATIONS[0].path, nbr_migrations_executed=1
    )

    await recorder.register(migrations=MIGRATIONS)
    await recorder.migration_started(position=0)
    await recorder.migration_ended(position=0, result=result)

    assert db.write_names == []


@dataclass(frozen=True)
class TransientWriteCase:
    name: str
    nbr_failures: int
    """The number of status writes that fail with a transient error before the others succeed."""
    expected_nbr_status_writes: int
    expected_nbr_logged_failures: int


TRANSIENT_WRITE_CASES = [
    TransientWriteCase(
        name="one_transient_error_is_retried",
        nbr_failures=1,
        expected_nbr_status_writes=2,
        expected_nbr_logged_failures=0,
    ),
    TransientWriteCase(
        name="a_transient_error_on_every_attempt_is_logged",
        nbr_failures=100,
        expected_nbr_status_writes=3,
        expected_nbr_logged_failures=1,
    ),
]


@pytest.mark.usefixtures("fast_record_write_retries")
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TRANSIENT_WRITE_CASES])
async def test_migration_started_retries_a_transient_error_then_logs_the_failure(
    test_case: TransientWriteCase, caplog: pytest.LogCaptureFixture
) -> None:
    db = TransientFailingDatabase(failing_query_name=STATUS_QUERY_NAME, nbr_failures=test_case.nbr_failures)
    recorder = ApplicationMigrationRecorder(store=build_schema_change_repository(db=db), step_id=STEP_ID)

    with caplog.at_level(logging.WARNING, logger="infrahub"):
        await recorder.migration_started(position=0)

    assert db.write_names == [STATUS_QUERY_NAME] * test_case.expected_nbr_status_writes
    failures = find_logged_events(caplog, event=STARTED_FAILURE_EVENT, step_id=STEP_ID, position=0)
    assert len(failures) == test_case.expected_nbr_logged_failures
