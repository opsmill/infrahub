from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import TransientError

from infrahub.core.constants import SYSTEM_USER_ID, SchemaPathType
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import (
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabaseMode
from tests.unit.core.schema_change.helpers import TRANSIENT_ERROR, TransientFailingDatabase

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.schema_change.repository import SchemaChangeRepository

SCHEMA_CHANGE_ID = "0c6f3e1a-9b2d-4e57-a8f4-3d1b7c9e2a60"
STEP_ID = "6e2a8d41-1f7c-4b93-b5e0-8c4d2f9a1b37"
PARENT_ID = "a3d95b72-4c1e-4f80-9e26-7b1f0c8d5e49"


def _create_schema_change(repository: SchemaChangeRepository) -> Awaitable[object]:
    operation = SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind="TestCar",
        section=SchemaOperationSection.ATTRIBUTES,
        element_name="color",
        value={"name": "color", "kind": "Text"},
    )
    return repository.create_schema_change(
        branch="main", operations=[operation], at=Timestamp(), user_id=SYSTEM_USER_ID, source=SchemaChangeSource.USER
    )


def _mark_applied(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.mark_applied(
        schema_change_id=SCHEMA_CHANGE_ID,
        step_id=STEP_ID,
        version=2,
        parent_id=PARENT_ID,
        applied_at=Timestamp(),
        user_id=SYSTEM_USER_ID,
    )


def _mark_failed(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.mark_failed(
        schema_change_id=SCHEMA_CHANGE_ID, step_id=STEP_ID, error="failed", user_id=SYSTEM_USER_ID
    )


def _create_migration_records(repository: SchemaChangeRepository) -> Awaitable[object]:
    migration = SchemaUpdateMigrationInfo(
        migration_name="node.attribute.add",
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="color"),
    )
    return repository.create_migration_records(step_id=STEP_ID, migrations=[migration])


def _set_migration_records_status(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.set_migration_records_status(
        step_id=STEP_ID,
        positions=[0],
        status=SchemaChangeMigrationStatus.RUNNING,
        nbr_migrations_executed=None,
        errors=[],
    )


def _get_step_status(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.get_step_status(step_id=STEP_ID)


def _get_staged_schema_change(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.get_staged_schema_change(branch="main")


def _get_highest_applied_version(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.get_highest_applied_version(branch="main")


def _list_running_staged_applies(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.list_running_staged_applies(branch=None)


def _fail_stopped_apply_step(repository: SchemaChangeRepository) -> Awaitable[object]:
    return repository.fail_stopped_apply_step(
        application_id=SCHEMA_CHANGE_ID, error="stopped", fail_running_migrations=False
    )


@dataclass(frozen=True)
class RecordStatementCase:
    name: str
    query_name: str
    run: Callable[[SchemaChangeRepository], Awaitable[object]]


RECORD_STATEMENT_CASES = [
    RecordStatementCase(name="create_schema_change", query_name="schema-change-create", run=_create_schema_change),
    RecordStatementCase(name="mark_applied", query_name="schema-change-mark-applied", run=_mark_applied),
    RecordStatementCase(name="mark_failed", query_name="schema-change-mark-failed", run=_mark_failed),
    RecordStatementCase(
        name="create_migration_records", query_name="schema-change-migration-create", run=_create_migration_records
    ),
    RecordStatementCase(
        name="set_migration_records_status",
        query_name="schema-change-migration-status-update",
        run=_set_migration_records_status,
    ),
    RecordStatementCase(
        name="fail_stopped_apply_step", query_name="schema-change-stopped-apply-step-fail", run=_fail_stopped_apply_step
    ),
    RecordStatementCase(name="get_step_status", query_name="schema-change-step-status", run=_get_step_status),
    RecordStatementCase(
        name="get_staged_schema_change", query_name="schema-change-staged", run=_get_staged_schema_change
    ),
    RecordStatementCase(
        name="get_highest_applied_version",
        query_name="schema-change-highest-version",
        run=_get_highest_applied_version,
    ),
    RecordStatementCase(
        name="list_running_staged_applies",
        query_name="schema-change-running-staged-apply-list",
        run=_list_running_staged_applies,
    ),
]


@pytest.mark.usefixtures("fast_record_write_retries")
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in RECORD_STATEMENT_CASES])
async def test_a_statement_outside_a_transaction_runs_again_after_a_transient_error(
    test_case: RecordStatementCase,
) -> None:
    db = TransientFailingDatabase(failing_query_name=test_case.query_name, nbr_failures=1)

    await test_case.run(build_schema_change_repository(db=db))

    assert db.write_names == [test_case.query_name, test_case.query_name]


@pytest.mark.usefixtures("fast_record_write_retries")
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in RECORD_STATEMENT_CASES])
async def test_a_statement_in_a_transaction_raises_a_transient_error_without_running_again(
    test_case: RecordStatementCase,
) -> None:
    db = TransientFailingDatabase(
        failing_query_name=test_case.query_name, nbr_failures=1, mode=InfrahubDatabaseMode.TRANSACTION
    )

    with pytest.raises(TransientError, match=rf"^{TRANSIENT_ERROR}$"):
        await test_case.run(build_schema_change_repository(db=db))

    assert db.write_names == [test_case.query_name]
