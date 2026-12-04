from uuid import uuid4

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.models import SchemaItemCause, SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from tests.unit.core.migrations.schema.helpers import full_schema_branch

CAR_NAME_UNIQUE = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingCar", field_name="name", property_name="unique"
)
TWO_CAUSES = [
    SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED),
    SchemaItemCause(operation_position=2, cause=SchemaOperationCause.DERIVED),
]


def test_validation_workflow_payload_leaves_out_the_causes_of_each_constraint() -> None:
    data = SchemaValidateMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        schema_branch=full_schema_branch(),
        constraints=[
            SchemaUpdateConstraintInfo(
                path=CAR_NAME_UNIQUE, constraint_name="attribute.unique.update", causes=TWO_CAUSES
            )
        ],
        is_isolated=False,
    )

    payload = data.model_dump(mode="json")

    assert payload["constraints"] == [
        {
            "path": {
                "path_type": "attribute",
                "schema_kind": "TestingCar",
                "schema_id": None,
                "field_name": "name",
                "property_name": "unique",
            },
            "constraint_name": "attribute.unique.update",
            "node_uuids": None,
        }
    ]
    rebuilt = SchemaValidateMigrationData(**payload)
    assert rebuilt.constraints == [
        SchemaUpdateConstraintInfo(path=CAR_NAME_UNIQUE, constraint_name="attribute.unique.update")
    ]
