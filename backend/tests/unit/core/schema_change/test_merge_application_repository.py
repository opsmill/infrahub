from __future__ import annotations

import pytest

from infrahub.core.schema_change.enums import SchemaOperationType
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.core.schema_change.operations import SchemaOperation

STEP_ID = "7b4e2d19-5a6c-4f08-b3d7-91c2e8a05f63"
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
