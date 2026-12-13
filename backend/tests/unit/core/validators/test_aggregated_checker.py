"""The detail of a violation is the part of its message that follows the node."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from neo4j import AsyncGraphDatabase

from infrahub.core.constants import PathType
from infrahub.core.path import DataPath
from infrahub.core.validators.aggregated_checker import AggregatedConstraintChecker
from infrahub.core.validators.model import SchemaViolation
from infrahub.database import InfrahubDatabase

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

CAR_KIND = "TestCar"
CAR_ID = "17d2"
REGEX_CONSTRAINT = "attribute.regex.update"
MESSAGE_UP_TO_THE_NODE = (
    "Attribute-level 'regex' constraint violation on schema 'TestCar'. Node (accord) is not compliant."
)


def data_path(
    field_name: str | None = None,
    property_name: str | None = None,
    value: str | int | None = None,
    peer_id: str | None = None,
) -> DataPath:
    return DataPath(
        branch="main",
        path_type=PathType.ATTRIBUTE,
        node_id=CAR_ID,
        kind=CAR_KIND,
        field_name=field_name,
        property_name=property_name,
        value=value,
        peer_id=peer_id,
    )


@pytest.fixture
async def checker() -> AsyncGenerator[AggregatedConstraintChecker]:
    # Building a driver opens no connection, and rendering a violation reads no database.
    driver = AsyncGraphDatabase.driver("bolt://127.0.0.1:9", auth=("neo4j", "unused"))
    yield AggregatedConstraintChecker(constraints=[], db=InfrahubDatabase(driver=driver))
    await driver.close()


@dataclass(frozen=True)
class ViolationDetailTestCase:
    name: str
    data_path: DataPath
    expected_detail: str
    expected_message: str


VIOLATION_DETAIL_TEST_CASES: list[ViolationDetailTestCase] = [
    ViolationDetailTestCase(
        name="value_of_a_field",
        data_path=data_path(field_name="name", value="accord"),
        expected_detail="name='accord'",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field name='accord'.",
    ),
    ViolationDetailTestCase(
        name="value_of_a_property_of_a_field",
        data_path=data_path(field_name="name", property_name="value", value="accord"),
        expected_detail="name.value='accord'",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field name.value='accord'.",
    ),
    ViolationDetailTestCase(
        name="id_of_a_peer",
        data_path=data_path(field_name="owner", peer_id="17d9"),
        expected_detail="owner.id=17d9",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field owner.id=17d9.",
    ),
    ViolationDetailTestCase(
        name="count_of_a_relationship",
        data_path=data_path(field_name="drivers", value=3),
        expected_detail="drivers=3",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field drivers=3.",
    ),
    ViolationDetailTestCase(
        name="count_of_zero_of_a_relationship",
        data_path=data_path(field_name="drivers", value=0),
        expected_detail="drivers=0",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field drivers=0.",
    ),
    ViolationDetailTestCase(
        name="empty_value_of_a_field",
        data_path=data_path(field_name="name", value=""),
        expected_detail="name=''",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field name=''.",
    ),
    ViolationDetailTestCase(
        name="value_and_peer_of_one_field",
        data_path=data_path(field_name="owner", value="john", peer_id="17d9"),
        expected_detail="owner='john',owner.id=17d9",
        expected_message=f"{MESSAGE_UP_TO_THE_NODE} The error relates to field owner='john',owner.id=17d9.",
    ),
    ViolationDetailTestCase(
        name="field_with_no_value_and_no_peer",
        data_path=data_path(field_name="name"),
        expected_detail="",
        expected_message=MESSAGE_UP_TO_THE_NODE,
    ),
    ViolationDetailTestCase(
        name="no_field",
        data_path=data_path(value="accord", peer_id="17d9"),
        expected_detail="",
        expected_message=MESSAGE_UP_TO_THE_NODE,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in VIOLATION_DETAIL_TEST_CASES])
async def test_violation_detail_is_the_part_of_the_message_after_the_node(
    checker: AggregatedConstraintChecker, test_case: ViolationDetailTestCase
) -> None:
    detail = checker.render_detail(data_path=test_case.data_path)
    violation = SchemaViolation(
        node_id=CAR_ID,
        node_kind=CAR_KIND,
        display_label="accord",
        full_display_label="Node accord (TestCar: 17d2)",
        detail=detail,
    )

    message = await checker.render_error_request(
        violation=violation, constraint_name=REGEX_CONSTRAINT, data_path=test_case.data_path
    )

    assert violation.detail == test_case.expected_detail
    assert message == test_case.expected_message
