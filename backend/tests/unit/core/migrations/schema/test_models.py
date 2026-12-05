import json
from uuid import uuid4

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaOperationCause, SchemaPathType
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.models import SchemaItemCause, SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.timestamp import Timestamp
from tests.unit.core.migrations.schema.helpers import full_schema_branch

MIGRATION_AT = "2026-03-04T05:06:07.123456Z"

CAR_NAME_UNIQUE = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestingCar", field_name="name", property_name="unique"
)
TWO_CAUSES = [
    SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED),
    SchemaItemCause(operation_position=2, cause=SchemaOperationCause.DERIVED),
]


def test_migration_flow_payload_writes_each_migration_whole_and_reads_its_causes_back() -> None:
    data = SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        new_schema=full_schema_branch(),
        previous_schema=full_schema_branch(),
        migrations=[
            SchemaUpdateMigrationInfo(path=CAR_NAME_UNIQUE, migration_name="attribute.unique.update", causes=TWO_CAUSES)
        ],
        at=Timestamp(MIGRATION_AT),
    )

    payload = data.model_dump_json()

    assert json.loads(payload)["migrations"] == [
        {
            "path": {
                "path_type": "attribute",
                "schema_kind": "TestingCar",
                "schema_id": None,
                "field_name": "name",
                "property_name": "unique",
            },
            "migration_name": "attribute.unique.update",
            "causes": [
                {"operation_position": 0, "cause": "stated"},
                {"operation_position": 2, "cause": "derived"},
            ],
        }
    ]
    rebuilt = SchemaApplyMigrationData.model_validate_json(payload)
    assert [migration.causes for migration in rebuilt.migrations] == [
        [
            SchemaItemCause(operation_position=0, cause=SchemaOperationCause.STATED),
            SchemaItemCause(operation_position=2, cause=SchemaOperationCause.DERIVED),
        ]
    ]
