from __future__ import annotations

import pytest

from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaOperationType
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from tests.unit.core.schema_change.helpers import TransientFailingDatabase

STEP_ID = "7b4e2d19-5a6c-4f08-b3d7-91c2e8a05f63"
APPLICATION_ID = "0e93c4a7-6d2b-4f15-8a90-c3e7b1d5f248"
SET_CAR_LABEL = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY, kind="TestCar", property_name="label", value="Car"
)


def test_a_copy_without_an_operation_cannot_be_built() -> None:
    with pytest.raises(ValueError, match=r"^The copy of a schema change needs at least one operation$"):
        SchemaChangeCopy(step_id=STEP_ID, version=3, operations=(), operation_positions=())


@pytest.mark.parametrize(
    "operation_positions",
    [pytest.param((), id="no_position"), pytest.param((0, 2), id="more_positions_than_operations")],
)
def test_a_copy_needs_one_stored_position_for_each_operation(operation_positions: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match=r"^The copy of a schema change needs one stored position for each operation$"):
        SchemaChangeCopy(
            step_id=STEP_ID, version=3, operations=(SET_CAR_LABEL,), operation_positions=operation_positions
        )


def _recording_database() -> TransientFailingDatabase:
    """A database that records the name of each query and fails none."""
    return TransientFailingDatabase(failing_query_name="", nbr_failures=0)


async def test_create_merge_application_without_a_step_raises_before_any_query() -> None:
    db = _recording_database()

    with pytest.raises(ValueError, match=r"^The application of a merge needs at least one step$"):
        await build_merge_application_repository(db=db).create_merge_application(
            branch="main", source_branch="branch-1", at=Timestamp(), steps=[], user_id=SYSTEM_USER_ID
        )

    assert db.write_names == []


@pytest.mark.parametrize(
    "status",
    [
        pytest.param(SchemaChangeApplicationStatus.APPLIED, id="applied"),
        pytest.param(SchemaChangeApplicationStatus.RUNNING, id="running"),
    ],
)
async def test_close_merge_application_refuses_a_status_that_does_not_close_a_merge_before_any_query(
    status: SchemaChangeApplicationStatus,
) -> None:
    db = _recording_database()

    with pytest.raises(ValueError, match=rf"^A merge application cannot be closed with the status {status.value}$"):
        await build_merge_application_repository(db=db).close_merge_application(
            application_id=APPLICATION_ID,
            status=status,
            error="Failed to merge branch 'branch-1'",
            user_id=SYSTEM_USER_ID,
        )

    assert db.write_names == []


@pytest.mark.usefixtures("fast_record_write_retries")
async def test_delete_unapplied_merge_applications_runs_again_after_a_transient_error() -> None:
    db = TransientFailingDatabase(
        failing_query_name="schema-change-merge-application-delete-unapplied", nbr_failures=1, row={"nbr_deleted": 2}
    )

    nbr_deleted = await build_merge_application_repository(db=db).delete_unapplied_merge_applications(
        source_branch="branch-1", batch_size=100
    )

    assert nbr_deleted == 2
    assert db.write_names == [
        "schema-change-merge-application-delete-unapplied",
        "schema-change-merge-application-delete-unapplied",
    ]
