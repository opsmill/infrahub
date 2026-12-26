"""Reading the schema of a branch with `staged=true` on `GET /api/schema`, `GET /api/schema/summary` and `GET /api/schema/{schema_kind}`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fastapi.testclient import TestClient

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "staged-schema"
STAGING_ACCOUNT_ID = "9d1f4f0e-0f8c-4a0f-8a3c-2b1f6f0e7d55"
WIDGET_KIND = "TestingWidget"
WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
READ_ENDPOINTS = ["/api/schema", "/api/schema/summary", f"/api/schema/{WIDGET_KIND}"]
ADD_FINISH = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="finish",
    value={"name": "finish", "kind": "Text", "optional": True},
)
RELABEL_COLOR_FROM_SHADE = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="color",
    property_name="label",
    value="Paint",
    previous_value="Shade",
)
REMOVE_WIDGET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=WIDGET_KIND, node_type=SchemaOperationNodeType.NODE
)
ADD_RACK = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=WIDGET_KIND,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="rack",
    value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
)


async def stage(db: InfrahubDatabase, operations: list[SchemaOperation]) -> None:
    """Stage the operations on the branch, which replaces the schema change staged on it before."""
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_NAME, operations=operations, at=Timestamp(), user_id=STAGING_ACCOUNT_ID
    )
    assert staged is not None


def widget_attribute_names(schema: dict[str, Any]) -> list[str]:
    [widget] = [node for node in schema["nodes"] if node["kind"] == WIDGET_KIND]
    return sorted(attribute["name"] for attribute in widget["attributes"])


class TestSchemaReadsWithStaged:
    """The methods run in definition order: the first one reads the branch before any schema change is staged on it."""

    @pytest.fixture(scope="class")
    async def branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, create_test_admin_scope_class: Node
    ) -> AsyncGenerator[Branch]:
        """A branch created from a stored default branch schema with the widget kind."""
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(
            db=db, branch=default_branch_scope_class, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR])
        )
        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        registered_branch = registry.branch.get(BRANCH_NAME)
        registry.branch[BRANCH_NAME] = branch
        yield branch
        get_staged_schema_cache().clear(branch=BRANCH_NAME)
        if registered_branch is None:
            registry.branch.pop(BRANCH_NAME, None)
        else:
            registry.branch[BRANCH_NAME] = registered_branch

    async def test_refuse_a_branch_without_a_staged_change(
        self, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        with client:
            responses = [
                client.get(f"{endpoint}?branch={BRANCH_NAME}&staged=true", headers=admin_headers)
                for endpoint in READ_ENDPOINTS
            ]

        expected_body = {
            "data": None,
            "errors": [
                {
                    "message": (
                        f"No schema change is staged on branch '{BRANCH_NAME}'. Stage schema files on the branch with "
                        "POST /api/schema/stage, or read the schema without staged=true."
                    ),
                    "extensions": {"code": 404},
                }
            ],
        }
        assert [(response.status_code, response.json()) for response in responses] == [(404, expected_body)] * 3

    async def test_return_the_schema_that_the_staged_change_would_produce(
        self, db: InfrahubDatabase, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        await stage(db=db, operations=[ADD_FINISH])

        with client:
            responses = {
                (endpoint, staged): client.get(
                    f"{endpoint}?branch={BRANCH_NAME}&staged={staged}", headers=admin_headers
                )
                for endpoint in READ_ENDPOINTS
                for staged in ("true", "false")
            }

        assert {key: response.status_code for key, response in responses.items()} == dict.fromkeys(responses, 200)
        schema, current_schema = (responses["/api/schema", staged].json() for staged in ("true", "false"))
        summary, current_summary = (responses["/api/schema/summary", staged].json() for staged in ("true", "false"))
        widget, current_widget = (
            responses[f"/api/schema/{WIDGET_KIND}", staged].json() for staged in ("true", "false")
        )
        assert (widget_attribute_names(schema), widget_attribute_names(current_schema)) == (
            ["color", "finish", "name"],
            ["color", "name"],
        )
        assert sorted(attribute["name"] for attribute in widget["attributes"]) == ["color", "finish", "name"]
        assert sorted(attribute["name"] for attribute in current_widget["attributes"]) == ["color", "name"]
        assert (schema.keys(), summary.keys(), widget.keys()) == (
            current_schema.keys(),
            current_summary.keys(),
            current_widget.keys(),
        )
        assert summary["main"] == schema["main"]
        assert current_summary["main"] == current_schema["main"]
        assert schema["main"] != current_schema["main"]
        assert summary["nodes"][WIDGET_KIND] == widget["hash"]
        assert current_summary["nodes"][WIDGET_KIND] == current_widget["hash"]
        assert widget["hash"] != current_widget["hash"]
        assert current_schema["main"] == registry.schema.get_schema_branch(name=BRANCH_NAME).get_hash()

    async def test_return_the_staged_schema_to_a_reader_without_an_account(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        client: TestClient,
        anonymous_access_allowed: None,
    ) -> None:
        await stage(db=db, operations=[ADD_FINISH])

        with client:
            response = client.get(f"/api/schema/{WIDGET_KIND}?branch={BRANCH_NAME}&staged=true")

        assert response.status_code == 200
        assert sorted(attribute["name"] for attribute in response.json()["attributes"]) == ["color", "finish", "name"]

    async def test_kind_refuses_a_kind_that_the_staged_schema_does_not_have(
        self, db: InfrahubDatabase, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        await stage(db=db, operations=[ADD_FINISH])

        with client:
            response = client.get(f"/api/schema/TestingGadget?branch={BRANCH_NAME}&staged=true", headers=admin_headers)

        assert (response.status_code, response.json()) == (
            422,
            {
                "data": None,
                "errors": [
                    {
                        "message": "Unable to find the schema 'TestingGadget' in the registry",
                        "extensions": {"code": 422},
                    }
                ],
            },
        )

    async def test_kind_refuses_a_kind_that_the_staged_change_removes_as_an_unknown_kind(
        self, db: InfrahubDatabase, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        await stage(db=db, operations=[REMOVE_WIDGET])

        with client:
            staged = client.get(f"/api/schema/{WIDGET_KIND}?branch={BRANCH_NAME}&staged=true", headers=admin_headers)
            current = client.get(f"/api/schema/{WIDGET_KIND}?branch={BRANCH_NAME}", headers=admin_headers)

        assert (staged.status_code, staged.json()) == (
            422,
            {
                "data": None,
                "errors": [
                    {
                        "message": f"Unable to find the schema '{WIDGET_KIND}' in the registry",
                        "extensions": {"code": 422},
                    }
                ],
            },
        )
        assert current.status_code == 200

    async def test_refuse_an_operation_that_no_longer_fits_with_its_position_and_current_value(
        self, db: InfrahubDatabase, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        await stage(db=db, operations=[ADD_FINISH, RELABEL_COLOR_FROM_SHADE])

        with client:
            responses = [
                client.get(f"{endpoint}?branch={BRANCH_NAME}&staged=true", headers=admin_headers)
                for endpoint in READ_ENDPOINTS
            ]

        expected_body = {
            "data": None,
            "errors": [
                {
                    "message": f"The operation at position 1 of the schema change staged on branch '{BRANCH_NAME}' no "
                    "longer fits the schema of the branch (value_changed). Stage the file again against the current "
                    "schema of the branch, or discard the staged schema change.",
                    "extensions": {"code": 422, "position": 1, "reason": "value_changed", "current_value": "Color"},
                }
            ],
        }
        assert [(response.status_code, response.json()) for response in responses] == [(422, expected_body)] * 3

    async def test_refuse_a_change_that_produces_a_schema_that_is_not_valid(
        self, db: InfrahubDatabase, branch: Branch, admin_headers: dict[str, str], client: TestClient
    ) -> None:
        await stage(db=db, operations=[ADD_RACK])

        with client:
            responses = [
                client.get(f"{endpoint}?branch={BRANCH_NAME}&staged=true", headers=admin_headers)
                for endpoint in READ_ENDPOINTS
            ]

        expected_body = {
            "data": None,
            "errors": [
                {
                    "message": f"The schema change staged on branch '{BRANCH_NAME}' would produce a schema that is not "
                    "valid: Unable to find the schema 'TestingRack' in the registry. Stage the file again against the "
                    "current schema of the branch, or discard the staged schema change.",
                    "extensions": {"code": 422},
                }
            ],
        }
        assert [(response.status_code, response.json()) for response in responses] == [(422, expected_body)] * 3
