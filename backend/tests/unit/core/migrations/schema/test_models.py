import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import GLOBAL_BRANCH_NAME, SchemaOperationCause, SchemaPathType
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope, CreatedNodesScope, MigrationNodeScope
from infrahub.core.models import SchemaItemCause, SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.timestamp import Timestamp
from tests.unit.core.migrations.schema.helpers import full_schema_branch

MIGRATION_AT = "2026-03-04T05:06:07.123456Z"
STEP_ID = "18a2cd5c-3f0b-4c41-9d3e-6a1d7c2b9e10"
USER_ID = "2b6f3e4a-91c7-4d1e-8a52-0c3d9f7e6b21"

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


def test_migration_flow_payload_reads_its_timestamp_user_and_step_back() -> None:
    data = SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        new_schema=full_schema_branch(),
        previous_schema=full_schema_branch(),
        migrations=[],
        at=Timestamp(MIGRATION_AT),
        user_id=USER_ID,
        step_id=STEP_ID,
    )

    payload = data.model_dump_json()

    written = json.loads(payload)
    assert (written["at"], written["user_id"], written["step_id"]) == (MIGRATION_AT, USER_ID, STEP_ID)
    rebuilt = SchemaApplyMigrationData.model_validate_json(payload)
    assert (rebuilt.at, rebuilt.user_id, rebuilt.step_id) == (Timestamp(MIGRATION_AT), USER_ID, STEP_ID)
    assert rebuilt.model_dump(mode="json") == written


WINDOW_START = "2026-03-01T00:00:00.000001Z"
EARLIER_STEP_AT = "2026-03-04T05:06:06.000000Z"


@dataclass(frozen=True, kw_only=True)
class NodeScopePayloadCase:
    name: str
    node_scope: MigrationNodeScope | None
    expected_payload: dict[str, Any] | None


NODE_SCOPE_PAYLOAD_CASES: list[NodeScopePayloadCase] = [
    NodeScopePayloadCase(name="no_scope", node_scope=None, expected_payload=None),
    NodeScopePayloadCase(
        name="nodes_created_in_a_window",
        node_scope=CreatedNodesScope(
            branches=["main", GLOBAL_BRANCH_NAME],
            created_from=Timestamp(WINDOW_START),
            created_to=Timestamp(MIGRATION_AT),
        ),
        expected_payload={
            "branches": ["main", "-global-"],
            "created_from": WINDOW_START,
            "created_to": MIGRATION_AT,
        },
    ),
    NodeScopePayloadCase(
        name="nodes_of_a_branch_diff",
        node_scope=BranchDiffNodesScope(diff_branch="branch-1"),
        expected_payload={"diff_branch": "branch-1"},
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in NODE_SCOPE_PAYLOAD_CASES])
def test_migration_flow_payload_reads_its_node_scope_and_earlier_timestamps_back(case: NodeScopePayloadCase) -> None:
    data = SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        new_schema=full_schema_branch(),
        previous_schema=full_schema_branch(),
        migrations=[],
        at=Timestamp(MIGRATION_AT),
        node_scope=case.node_scope,
        operation_ats=[Timestamp(EARLIER_STEP_AT)],
    )

    payload = data.model_dump_json()

    written = json.loads(payload)
    assert written["node_scope"] == case.expected_payload
    assert written["operation_ats"] == [EARLIER_STEP_AT]
    rebuilt = SchemaApplyMigrationData.model_validate_json(payload)
    assert rebuilt.node_scope == case.node_scope
    assert rebuilt.operation_ats == [Timestamp(EARLIER_STEP_AT)]


def test_migration_flow_payload_has_no_scope_and_no_earlier_timestamp_by_default() -> None:
    data = SchemaApplyMigrationData(
        branch=Branch(name="main", uuid=uuid4()),
        new_schema=full_schema_branch(),
        previous_schema=full_schema_branch(),
        migrations=[],
        at=Timestamp(MIGRATION_AT),
    )

    assert data.node_scope is None
    assert data.operation_ats == []
