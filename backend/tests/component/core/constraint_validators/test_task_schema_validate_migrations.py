import logging

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.database import InfrahubDatabase
from tests.component.core.constraint_validators.helpers import (
    CHECKER_BUILD_ERROR,
    RAISING_CHECKER_ERROR,
    checker_that_fails_to_build_registered,
    raising_checker_registered,
)
from tests.conftest import TestHelper

PERSON_NAME_PATH = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name")


async def test_schema_validate_migrations(
    db: InfrahubDatabase,
    default_branch: Branch,
    prefect_test_fixture: None,
    car_accord_main: Node,
    car_volt_main: Node,
    person_john_main: Node,
    helper: TestHelper,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    person_schema = schema.get(name="TestPerson")
    name_attr = person_schema.get_attribute(name="name")
    name_attr.parameters.regex = r"^[A-Z]+$"
    schema.set(name="TestPerson", schema=person_schema)

    constraints = [
        SchemaUpdateConstraintInfo(
            constraint_name="attribute.regex.update",
            path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestPerson", field_name="name"),
        )
    ]

    message = SchemaValidateMigrationData(
        branch=default_branch, schema_branch=schema, constraints=constraints, is_isolated=True
    )
    responses = await schema_validate_migrations(message=message)

    assert len(responses) == 1
    assert responses[0].has_failed is True
    assert responses[0].error is None
    assert [(violation.node_id, violation.detail, violation.message) for violation in responses[0].violations] == [
        (
            person_john_main.id,
            "name='John'",
            "Attribute-level 'regex' constraint violation on schema 'TestPerson'. Node (John) is not compliant."
            " The error relates to field name='John'.",
        )
    ]


async def test_checker_that_raises_gives_a_response_with_the_error_and_no_violation_and_logs_the_error(
    db: InfrahubDatabase,
    default_branch: Branch,
    prefect_test_fixture: None,
    person_john_main: Node,
    caplog: pytest.LogCaptureFixture,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

    with raising_checker_registered():
        responses = await schema_validate_migrations(
            message=SchemaValidateMigrationData(
                branch=default_branch,
                schema_branch=schema,
                constraints=[
                    SchemaUpdateConstraintInfo(constraint_name="attribute.regex.update", path=PERSON_NAME_PATH)
                ],
                is_isolated=True,
            )
        )

    assert responses == [
        SchemaValidatorPathResponseData(
            constraint_name="attribute.regex.update",
            schema_path=PERSON_NAME_PATH,
            violations=[],
            error=RAISING_CHECKER_ERROR,
        )
    ]
    [logged] = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert logged.getMessage() == "The validation of attribute.regex.update on schema/TestPerson/name failed"
    assert logged.exc_info is not None
    assert str(logged.exc_info[1]) == RAISING_CHECKER_ERROR


async def test_validation_task_that_fails_gives_a_response_with_its_error_for_its_constraint(
    db: InfrahubDatabase,
    default_branch: Branch,
    prefect_test_fixture: None,
    person_john_main: Node,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()

    with checker_that_fails_to_build_registered():
        responses = await schema_validate_migrations(
            message=SchemaValidateMigrationData(
                branch=default_branch,
                schema_branch=schema,
                constraints=[
                    SchemaUpdateConstraintInfo(constraint_name="attribute.regex.update", path=PERSON_NAME_PATH)
                ],
                is_isolated=True,
            )
        )

    assert responses == [
        SchemaValidatorPathResponseData(
            constraint_name="attribute.regex.update",
            schema_path=PERSON_NAME_PATH,
            violations=[],
            error=CHECKER_BUILD_ERROR,
        )
    ]
