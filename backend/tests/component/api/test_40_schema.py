import asyncio
import threading
import typing
from collections.abc import AsyncGenerator, Callable, Generator
from typing import Any

import anyio
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from infrahub_sdk.schema.generated.read import (
    AttributeSchemaRead,
    GenericSchemaRead,
    NodeSchemaRead,
    RelationshipSchemaRead,
)

from infrahub import config, lock
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import RESERVED_ATTR_REL_HIERARCHICAL_NAMES, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.schema import NodeSchema, SchemaRoot, core_models
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.component.core.schema_change.helpers import load_schema_file
from tests.conftest import BusRPCMock, TestHelper
from tests.helpers.schema_change import build_seeded_operations, refusal_blocks_with_sorted_messages
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.helpers.schema_lock import ActingLockRegistry, SchemaLockAction


async def test_schema_read_endpoint_default_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(
            "/api/schema",
            headers=client_headers,
        )

    assert response.status_code == 200
    assert response.json() is not None

    schema = response.json()
    core_nodes = [node for node in core_models["nodes"] if node["namespace"] != "Internal"]
    core_generics = [node for node in core_models["generics"] if node["namespace"] != "Internal"]

    expected_nodes = {dict(item).get("name") for item in core_nodes + car_person_schema_generics.nodes}
    expected_generics = {dict(item).get("name") for item in core_generics + car_person_schema_generics.generics}

    assert "nodes" in schema
    assert "generics" in schema
    assert len(schema["nodes"]) == len(expected_nodes)
    assert len(schema["generics"]) == len(expected_generics)

    generics = {item["kind"]: item for item in schema["generics"]}
    assert generics["TestCar"]["used_by"]


async def test_schema_read_endpoint_visibility(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    """GET /api/schema exposes read-level fields and never leaks internal or unclassified fields.

    The read-back is serialised consistently with the generated read model: every read-level
    field (``inherited``/``used_by`` and the derived hierarchy fields) is present, the internal
    parent back-reference (``node``) is never returned, and no field outside the read model's
    visibility appears in the payload. ``hash`` and ``kind`` are the only response-level additions.
    """
    with client:
        response = client.get("/api/schema", headers=client_headers)

    assert response.status_code == 200
    schema = response.json()

    response_additions = {"hash", "kind"}
    node_allowed = set(NodeSchemaRead.model_fields) | response_additions
    generic_allowed = set(GenericSchemaRead.model_fields) | response_additions
    # AttributeSchemaRead is a discriminated union of per-kind variants; the read-back may carry any
    # kind, so the allowed-field set is the union of every variant's fields.
    attribute_union = typing.get_args(typing.get_args(AttributeSchemaRead)[0])
    attribute_fields: set[str] = set().union(*(set(variant.model_fields) for variant in attribute_union))
    relationship_fields = set(RelationshipSchemaRead.model_fields)

    # A read-level field derived from generic inheritance is present and populated.
    generics = {item["kind"]: item for item in schema["generics"]}
    assert generics["TestCar"]["used_by"]

    def assert_members_visibility(node: dict) -> bool:
        saw_inherited = False
        for attribute in node["attributes"]:
            unexpected = set(attribute) - attribute_fields
            assert not unexpected, f"attribute leaked non-read fields: {unexpected}"
            assert "inherited" in attribute  # read-level field is visible on read-back
            assert "node" not in attribute  # internal parent back-reference is never returned
            saw_inherited = saw_inherited or bool(attribute["inherited"])
        for relationship in node["relationships"]:
            unexpected = set(relationship) - relationship_fields
            assert not unexpected, f"relationship leaked non-read fields: {unexpected}"
            assert "inherited" in relationship
            assert "hierarchical" in relationship  # derived read-level field
            assert "node" not in relationship
        return saw_inherited

    saw_inherited_attribute = False
    for node in schema["nodes"]:
        unexpected = set(node) - node_allowed
        assert not unexpected, f"node leaked non-read fields: {unexpected}"
        assert "hierarchy" in node  # derived read-level field
        saw_inherited_attribute = assert_members_visibility(node) or saw_inherited_attribute

    for generic in schema["generics"]:
        unexpected = set(generic) - generic_allowed
        assert not unexpected, f"generic leaked non-read fields: {unexpected}"
        assert "used_by" in generic
        assert_members_visibility(generic)

    # At least one attribute inherited from a generic is flagged with the read-level `inherited`.
    assert saw_inherited_attribute


async def test_schema_read_endpoint_branch1(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    await create_branch(branch_name="branch1", db=db)

    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.get(
            "/api/schema?branch=branch1",
            headers=client_headers,
        )

    assert response.status_code == 200
    assert response.json() is not None

    schema = response.json()

    core_nodes = [node for node in core_models["nodes"] if node["namespace"] != "Internal"]

    expected_nodes = {dict(node).get("name") for node in core_nodes + car_person_schema_generics.nodes}
    assert "nodes" in schema
    assert len(schema["nodes"]) == len(expected_nodes)


async def test_schema_read_endpoint_wrong_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_data_generic: dict[str, Node],
) -> None:
    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.get(
            "/api/schema?branch=notvalid",
            headers=client_headers,
        )

    assert response.status_code == 400
    assert response.json() is not None


async def test_schema_load_blocked_on_merged_branch(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    """Test that schema load returns 422 on merged branches."""
    branch = await create_branch(branch_name="merged-schema-test", db=db)
    branch.status = BranchStatus.MERGED
    await branch.save(db=db)
    registry.branch[branch.name] = branch

    with client:
        response = client.post(
            f"/api/schema/load?branch={branch.name}",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("infra_simple_01.json")]},
        )

    assert response.status_code == 422
    assert "has been merged and is read-only" in response.json()["errors"][0]["message"]


async def test_schema_load_blocked_on_need_rebase_branch(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    """Test that schema load returns 422 on branches needing rebase."""
    branch = await create_branch(branch_name="rebase-schema-test", db=db)
    branch.status = BranchStatus.NEED_REBASE
    await branch.save(db=db)
    registry.branch[branch.name] = branch

    with client:
        response = client.post(
            f"/api/schema/load?branch={branch.name}",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("infra_simple_01.json")]},
        )

    assert response.status_code == 422
    assert "must be rebased" in response.json()["errors"][0]["message"]


async def test_schema_summary_default_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(
            "/api/schema/summary",
            headers=client_headers,
        )

    assert response.status_code == 200
    assert response.json() is not None

    schema = response.json()

    assert "nodes" in schema
    assert "generics" in schema
    assert isinstance(schema["nodes"][InfrahubKind.TAG], str)


async def test_schema_kind_default_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(
            f"/api/schema/{InfrahubKind.TAG}",
            headers=client_headers,
        )

    assert response.status_code == 200
    assert response.json() is not None

    schema = response.json()

    assert "id" in schema
    assert "hash" in schema
    assert "relationships" in schema


async def test_json_schema_kind_default_branch(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(
            f"/api/schema/json_schema/{InfrahubKind.IPPREFIX}",
            headers=client_headers,
        )

    assert response.status_code == 200
    assert response.json() is not None

    schema = response.json()

    assert "$schema" in schema
    assert "title" in schema
    assert "type" in schema
    assert "properties" in schema
    assert "required" in schema
    assert "description" in schema
    assert "prefix" in schema["properties"]["member_type"]["enum"]


async def test_json_schema_kind_with_list_attribute(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(f"/api/schema/json_schema/{InfrahubKind.GRAPHQLQUERY}", headers=client_headers)

    assert response.status_code == 200
    operations = response.json()["properties"]["operations"]
    assert operations["type"] == "array"
    assert operations["items"] == {}


async def test_schema_kind_not_valid(
    db: InfrahubDatabase,
    client: TestClient,
    client_headers: dict[str, str],
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    car_person_data_generic: dict[str, Node],
) -> None:
    with client:
        response = client.get(
            "/api/schema/NotPresent",
            headers=client_headers,
        )

    assert response.status_code == 422
    assert response.json()["errors"][0]["message"] == "Unable to find the schema 'NotPresent' in the registry"


async def test_schema_load_permission_failure(
    db: InfrahubDatabase,
    client: TestClient,
    first_account: Node,
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    token = await Node.init(db=db, schema=InfrahubKind.ACCOUNTTOKEN)
    await token.new(db=db, token="unprivileged", account=first_account)
    await token.save(db=db)

    # Load the schema in the database
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db)

    # Must execute in a with block to execute the startup/shutdown event
    with client:
        response = client.post(
            "/api/schema/load",
            headers={"X-INFRAHUB-KEY": "unprivileged"},
            json={"schemas": [helper.schema_file("infra_simple_01.json")]},
        )

    assert response.status_code == 403
    assert response.json()["errors"][0]["message"] == "You are not allowed to manage the schema"


async def test_schema_load_restricted_namespace(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("restricted_namespace_01.json")]},
        )

    assert response.status_code == 422
    assert response.json()["errors"][0]["message"] == "Restricted namespace 'Internal' used on 'Timestamp'"


async def test_schema_load_endpoint_not_valid_simple_02(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("not_valid_simple_02.json")]},
        )

    assert response.status_code == 422


async def test_schema_load_endpoint_not_valid_simple_03(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("not_valid_simple_03.json")]},
        )

    assert response.status_code == 422


async def test_schema_load_endpoint_not_valid_simple_04(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("not_valid_simple_04.json")]},
        )

    assert response.status_code == 422


async def test_schema_load_endpoint_not_valid_simple_05(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("not_valid_simple_05.json")]},
        )

    assert response.status_code == 422
    assert (
        response.json()["detail"][0]["msg"]
        == "Value error, Name can not be set to a reserved keyword 'None' is not allowed."
    )


async def test_schema_load_endpoint_not_valid_with_generics_02(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    # Must execute in a with block to execute the startup/shutdown events
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("not_valid_w_generics_02.json")]},
        )

    assert response.status_code == 422


async def test_schema_load_endpoint_python_keyword_attribute(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    """Test that loading a schema with Python keyword as attribute name fails with proper error."""
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("python_keyword_from.json")]},
        )

    assert response.status_code == 422
    assert (
        "Python keyword 'from' cannot be used as an attribute name on 'InfraRoutingPolicy'"
        in response.json()["errors"][0]["message"]
    )


async def test_schema_load_endpoint_constraints_not_valid(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    rpc_bus: BusRPCMock,
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    car_person_schema: SchemaBranch,
    car_accord_main: Node,
    car_volt_main: Node,
    person_john_main: Node,
    helper: TestHelper,
) -> None:
    # Load the schema in the database
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db)

    person_schema = {
        "name": "Person",
        "namespace": "Test",
        "default_filter": "name__value",
        "display_label": "name__value",
        "branch": "aware",
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True, "regex": "^[A-Z]+$"},
            {"name": "height", "kind": "Number", "optional": True},
        ],
        "relationships": [{"name": "cars", "peer": "TestCar", "cardinality": "many", "direction": "inbound"}],
    }

    # Must execute in a with block to execute the startup/shutdown events
    # async with AsyncClient(app=app, base_url="http://test") as ac:
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [{"version": "1.0", "nodes": [person_schema]}]},
        )

    error_message = (
        "attribute.parameters.regex.update on TestPerson.name failed."
        " Cause: the change of 'parameters.regex' on the attribute 'name' of TestPerson.\n"
        "Attribute-level 'regex' constraint violation on schema 'TestPerson'."
        f" Node (John) is not compliant."
        f" The error relates to field name='{person_john_main.name.value}'."
    )
    assert response.json() == {
        "data": None,
        "errors": [{"extensions": {"code": 422}, "message": error_message}],
    }
    assert response.status_code == 422


async def test_schema_load_absent_choice_rejected_while_in_use(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    rpc_bus: BusRPCMock,
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    criticality_schema: NodeSchema,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db)
    criticality = await Node.init(db=db, schema=criticality_schema)
    await criticality.new(db=db, name="med", level=4, status="passive")
    await criticality.save(db=db)

    status_attribute = {
        "name": "status",
        "kind": "Dropdown",
        "optional": True,
        "choices": [{"name": "passive", "state": "absent"}],
    }
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={
                "schemas": [
                    {
                        "version": "1.0",
                        "nodes": [
                            {
                                "name": "Criticality",
                                "namespace": "Test",
                                "inherit_from": ["TestGenericCriticality"],
                                "attributes": [status_attribute],
                            }
                        ],
                    }
                ]
            },
        )

    error_message = (
        "attribute.choices.update on TestCriticality.status failed."
        " Cause: the change of 'choices' on the attribute 'status' of TestCriticality.\n"
        "Attribute-level 'choices' constraint violation on schema 'TestCriticality'."
        " Node (Med) is not compliant. The error relates to field status='passive'."
    )
    assert response.json() == {"data": None, "errors": [{"extensions": {"code": 422}, "message": error_message}]}
    assert response.status_code == 422
    status_choices = registry.schema.get(name="TestCriticality", branch=default_branch).get_attribute("status").choices
    assert status_choices is not None
    assert sorted(choice.name for choice in status_choices) == ["active", "passive"]


async def test_schema_check_refusal_names_the_change_that_caused_each_failed_validation(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    rpc_bus: BusRPCMock,
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    car_person_schema: SchemaBranch,
    person_john_main: Node,
    person_jane_main: Node,
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    await registry.schema.load_schema_to_db(schema=schema, branch=default_branch, db=db)
    default_branch.update_schema_hash()
    await default_branch.save(db=db)
    stored_hash_before = (await Branch.get_by_name(db=db, name=default_branch.name)).active_schema_hash
    assert stored_hash_before.main == schema.get_hash()
    person_schema = {
        "name": "Person",
        "namespace": "Test",
        "default_filter": "name__value",
        "display_label": "name__value",
        "branch": "aware",
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            {"name": "height", "kind": "Number", "optional": True, "unique": True},
        ],
        "relationships": [{"name": "cars", "peer": "TestCar", "cardinality": "many", "direction": "inbound"}],
    }

    with client:
        response = client.post(
            "/api/schema/check",
            headers=admin_headers,
            json={"schemas": [{"version": "1.0", "nodes": [person_schema]}]},
        )

    expected_blocks = [
        (
            "attribute.unique.update on TestPerson.height failed."
            " Cause: the change of 'unique' on the attribute 'height' of TestPerson.",
            sorted(
                "Attribute-level 'unique' constraint violation on schema 'TestPerson'."
                f" Node ({person}) is not compliant. The error relates to field height='180'."
                for person in ("John", "Jane")
            ),
        ),
        (
            "node.uniqueness_constraints.update on TestPerson failed."
            " Cause: the change of 'unique' on the attribute 'height' of TestPerson (derived by schema processing).",
            sorted(
                "Node-level 'uniqueness_constraints' constraint violation on schema 'TestPerson'."
                f" Node ({person}) is not compliant. The error relates to field height.value='180'."
                for person in ("John", "Jane")
            ),
        ),
    ]
    assert response.status_code == 422
    [error] = response.json()["errors"]
    assert response.json() == {"data": None, "errors": [{"extensions": {"code": 422}, "message": error["message"]}]}
    assert refusal_blocks_with_sorted_messages(refusal=error["message"]) == expected_blocks
    assert registry.schema.get(name="TestPerson", branch=default_branch).get_attribute("height").unique is False
    stored_branch = await Branch.get_by_name(db=db, name=default_branch.name)
    assert stored_branch.active_schema_hash == stored_hash_before


@pytest.mark.parametrize("allow_anonymous_access", [False, True])
async def test_schema_read_endpoints_anonymous_account(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    car_person_schema_generics: SchemaRoot,
    allow_anonymous_access: bool,
) -> None:
    config.SETTINGS.main.allow_anonymous_access = allow_anonymous_access

    with client:
        response = client.get("/api/schema")

    assert response.status_code == 200 if allow_anonymous_access else 401

    with client:
        response = client.get("/api/schema/TestCar")

    assert response.status_code == 200 if allow_anonymous_access else 401

    with client:
        response = client.get("/api/schema/summary")

    assert response.status_code == 200 if allow_anonymous_access else 401

    with client:
        response = client.get("/api/schema/json_schema/TestCar")

    assert response.status_code == 200 if allow_anonymous_access else 401


@pytest.mark.parametrize(
    "reserved_name",
    [pytest.param(reserved_name, id=reserved_name) for reserved_name in RESERVED_ATTR_REL_HIERARCHICAL_NAMES],
)
async def test_schema_load_restricted_names(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
    reserved_name: str,
) -> None:
    schema = helper.schema_file("restricted_names_01.json")
    schema["nodes"][1]["relationships"][0]["name"] = reserved_name
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [schema]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == f"TestingParent: {reserved_name} isn't allowed as a relationship name on hierarchical nodes."
    )

    schema = helper.schema_file("restricted_names_02.json")
    schema["nodes"][1]["attributes"][0]["name"] = reserved_name
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [schema]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == f"TestingParent: {reserved_name} isn't allowed as an attribute name on hierarchical nodes."
    )


async def test_schema_load_reserved_suffix_attribute(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("reserved_suffix_attribute_01.json")]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == "Reserved suffix '_from_resource_pool' used on attribute 'foo_from_resource_pool' in 'TestTestNode'"
    )


async def test_schema_load_reserved_suffix_relationship(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/load",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("reserved_suffix_relationship_01.json")]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == "Reserved suffix '_from_resource_pool' used on relationship 'bar_from_resource_pool' in 'TestTestNode'"
    )


async def test_schema_check_reserved_suffix_attribute(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/check",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("reserved_suffix_attribute_01.json")]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == "Reserved suffix '_from_resource_pool' used on attribute 'foo_from_resource_pool' in 'TestTestNode'"
    )


async def test_schema_check_warns_on_number_pool_shorthand(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
) -> None:
    payload = {
        "version": "1.0",
        "nodes": [
            {
                "name": "Vlan",
                "namespace": "Test",
                "attributes": [
                    {
                        "name": "vlan_id",
                        "kind": "NumberPool",
                        "read_only": True,
                        "parameters": {"start_range": 100, "end_range": 200},
                    }
                ],
            }
        ],
    }

    with client:
        response = client.post("/api/schema/check", headers=admin_headers, json={"schemas": [payload]})

    assert response.status_code == 202, response.text
    assert response.json()["warnings"] == [
        {
            "type": "deprecation",
            "kinds": [{"kind": "TestVlan", "field": "vlan_id"}],
            "message": "Use of 'start_range' and 'end_range' on NumberPool attributes is deprecated, "
            "use 'ranges' instead",
        }
    ]


async def test_schema_check_reserved_suffix_relationship(
    db: InfrahubDatabase,
    client: TestClient,
    admin_headers: dict[str, str],
    default_branch: Branch,
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    authentication_base: Node,
    helper: TestHelper,
) -> None:
    with client:
        response = client.post(
            "/api/schema/check",
            headers=admin_headers,
            json={"schemas": [helper.schema_file("reserved_suffix_relationship_01.json")]},
        )

    assert response.status_code == 422
    assert (
        response.json()["errors"][0]["message"]
        == "Reserved suffix '_from_resource_pool' used on relationship 'bar_from_resource_pool' in 'TestTestNode'"
    )


@pytest.fixture
def client_acting_on_the_schema_lock(
    client: TestClient,
) -> Generator[Callable[[SchemaLockAction], TestClient]]:
    """Start the client, and return a function that makes its requests run an action when they wait for the schema lock.

    The application replaces the lock registry when it starts, so the acting registry is installed afterwards.
    """
    with client:
        app = client.app
        assert isinstance(app, FastAPI)
        service: InfrahubServices = app.state.service
        portal = client.portal
        assert portal is not None
        original_registry = lock.registry

        def install(action: SchemaLockAction) -> TestClient:
            lock.registry = ActingLockRegistry(
                service=service, local_only=original_registry.connection is None, action=action
            )
            return client

        try:
            yield install
        finally:
            lock.registry = original_registry
            portal.call(MergeWriteBlocker(cache=service.cache).delete)


async def _start_a_merge(service: InfrahubServices) -> None:
    await MergeWriteBlocker(cache=service.cache).set(branch="feature", state=MergeProtectionState.MERGING)


_WIDGET_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {"name": "Widget", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text", "unique": True}]}
    ],
}


async def _describe_feature_while_waiting(service: InfrahubServices) -> None:
    async with service.database.start_session() as db:
        feature = await Branch.get_by_name(db=db, name="feature")
        feature.description = "changed while the load waited"
        await feature.save(db=db)


async def _complete_the_merge_of_feature(service: InfrahubServices) -> None:
    async with service.database.start_session() as db:
        feature = await Branch.get_by_name(db=db, name="feature")
        feature.status = BranchStatus.MERGED
        await feature.save(db=db)


async def test_schema_load_refused_when_a_merge_starts_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    helper: TestHelper,
    admin_headers: dict[str, str],
    client_acting_on_the_schema_lock: Callable[[SchemaLockAction], TestClient],
) -> None:
    """A load that passed the write check before a merge started refuses to write once it holds the schema lock."""
    original_hash = registry.schema.get_schema_branch(name=default_branch.name).get_hash()
    original_stored_hash = (await registry.schema.load_schema_from_db(db=db, branch=default_branch)).get_hash()

    response = client_acting_on_the_schema_lock(_start_a_merge).post(
        "/api/schema/load",
        headers=admin_headers,
        json={"schemas": [helper.schema_file("infra_simple_01.json")]},
    )

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [
        "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."
    ]
    assert registry.schema.get_schema_branch(name=default_branch.name).get_hash() == original_hash
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    assert stored_schema.get_hash() == original_stored_hash
    assert not stored_schema.has(name="TestDevice")


async def test_schema_load_refused_when_its_branch_is_merged_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    helper: TestHelper,
    admin_headers: dict[str, str],
    client_acting_on_the_schema_lock: Callable[[SchemaLockAction], TestClient],
) -> None:
    """A load on a branch whose merge completed while it waited for the schema lock refuses to write to it."""
    feature = await create_branch(branch_name="feature", db=db)
    registry.branch[feature.name] = feature
    original_stored_hash = (await registry.schema.load_schema_from_db(db=db, branch=feature)).get_hash()

    response = client_acting_on_the_schema_lock(_complete_the_merge_of_feature).post(
        "/api/schema/load?branch=feature",
        headers=admin_headers,
        json={"schemas": [helper.schema_file("infra_simple_01.json")]},
    )

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [
        "Branch 'feature' has been merged and is read-only. No modifications are allowed."
    ]
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=feature)
    assert stored_schema.get_hash() == original_stored_hash
    assert not stored_schema.has(name="TestDevice")


async def test_schema_load_keeps_a_branch_change_made_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    admin_headers: dict[str, str],
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    client_acting_on_the_schema_lock: Callable[[SchemaLockAction], TestClient],
) -> None:
    """A load saves the branch as the database holds it once the load has the schema lock, not as the request read it."""
    feature = await create_branch(branch_name="feature", db=db)
    registry.branch[feature.name] = feature

    response = client_acting_on_the_schema_lock(_describe_feature_while_waiting).post(
        "/api/schema/load?branch=feature",
        headers=admin_headers,
        json={"schemas": [_WIDGET_SCHEMA]},
    )

    assert response.status_code == 200
    stored_feature = await Branch.get_by_name(db=db, name="feature")
    assert stored_feature.description == "changed while the load waited"
    assert stored_feature.active_schema_hash.main == response.json()["hash"]
    assert (await registry.schema.load_schema_from_db(db=db, branch=stored_feature)).has(name="TestingWidget")


class HeldInfrahubEvent(MemoryInfrahubEvent):
    """Records each event, then holds the send until the test lets it end, so a request can be cancelled meanwhile."""

    def __init__(self) -> None:
        super().__init__()
        self.sending = threading.Event()
        self.end_send = threading.Event()

    async def send(self, event: typing.Any) -> None:
        await super().send(event=event)
        self.sending.set()
        # The test sets the event from its own thread, which an asyncio event cannot be set from.
        await asyncio.to_thread(self.end_send.wait, 60)


_GADGET_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {"name": "Gadget", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text", "unique": True}]}
    ],
}


async def test_schema_load_cancelled_while_it_holds_the_schema_lock_releases_the_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    admin_headers: dict[str, str],
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A load whose request is cancelled while it holds the global schema lock releases it, so the next load runs."""
    with client:
        app = client.app
        assert isinstance(app, FastAPI)
        portal = client.portal
        assert portal is not None
        assert lock.registry.connection is not None
        held_event = HeldInfrahubEvent()
        monkeypatch.setattr(app.state.service, "event", held_event)

        async def load(schema: dict[str, typing.Any]) -> httpx.Response:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                return await http.post("/api/schema/load", headers=admin_headers, json={"schemas": [schema]})

        async def load_within_deadline(schema: dict[str, typing.Any]) -> httpx.Response:
            with anyio.fail_after(60):
                return await load(schema)

        cancelled_load = portal.start_task_soon(load, _WIDGET_SCHEMA)
        assert held_event.sending.wait(timeout=60)
        cancelled_load.cancel()
        held_event.end_send.set()

        response = portal.call(load_within_deadline, _GADGET_SCHEMA)

    assert response.status_code == 200
    assert [event.branch_name for event in held_event.events] == ["main", "main"]
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    assert stored_schema.has(name="TestingWidget")
    assert stored_schema.has(name="TestingGadget")


_STAGED_BRANCH = "staged-feature"
_STAGING_ACCOUNT_ID = "9d1f4f0e-0f8c-4a0f-8a3c-2b1f6f0e7d55"


async def _stage_a_schema_change(db: InfrahubDatabase) -> str:
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=_STAGED_BRANCH,
        operations=build_seeded_operations(nbr_operations=2),
        at=Timestamp(),
        user_id=_STAGING_ACCOUNT_ID,
    )
    assert staged is not None
    return staged.schema_change_id


class _StagingWhileTheLoadWaits:
    """Stages a schema change on the branch while the load waits for the schema lock, and keeps its ID."""

    def __init__(self) -> None:
        self.staged_ids: list[str] = []

    async def __call__(self, service: InfrahubServices) -> None:
        async with service.database.start_session() as db:
            self.staged_ids.append(await _stage_a_schema_change(db=db))


async def _read_staged_id(db: InfrahubDatabase) -> str | None:
    staged = await build_schema_change_repository(db=db).get_staged_schema_change(branch=_STAGED_BRANCH)
    return None if staged is None else str(staged.schema_change.uuid)


async def test_schema_load_refused_when_a_schema_change_is_staged_while_it_waits_for_the_schema_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    admin_headers: dict[str, str],
    client_acting_on_the_schema_lock: Callable[[SchemaLockAction], TestClient],
) -> None:
    """A load without force refuses a branch whose schema change was staged after the load passed its first checks."""
    branch = await create_branch(branch_name=_STAGED_BRANCH, db=db)
    registry.branch[branch.name] = branch
    staging = _StagingWhileTheLoadWaits()

    response = client_acting_on_the_schema_lock(staging).post(
        f"/api/schema/load?branch={_STAGED_BRANCH}",
        headers=admin_headers,
        json={"schemas": [_WIDGET_SCHEMA]},
    )

    assert response.status_code == 422
    assert [error["message"] for error in response.json()["errors"]] == [
        f"A schema change is staged on branch '{_STAGED_BRANCH}'. Apply it with SchemaChangeStagedApply or discard "
        "it with SchemaChangeStagedDiscard, or retry with force set to true."
    ]
    assert not (await registry.schema.load_schema_from_db(db=db, branch=branch)).has(name="TestingWidget")
    assert len(staging.staged_ids) == 1
    assert await _read_staged_id(db=db) == staging.staged_ids[0]


async def test_schema_load_that_changes_nothing_is_accepted_while_a_schema_change_is_staged(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    admin_headers: dict[str, str],
    client: TestClient,
) -> None:
    branch = await create_branch(branch_name=_STAGED_BRANCH, db=db)
    registry.branch[branch.name] = branch
    staged_id = await _stage_a_schema_change(db=db)
    schema_hash = registry.schema.get_schema_branch(name=_STAGED_BRANCH).get_hash()

    with client:
        response = client.post(
            f"/api/schema/load?branch={_STAGED_BRANCH}", headers=admin_headers, json={"schemas": [{"version": "1.0"}]}
        )

    assert response.status_code == 200
    assert (response.json()["hash"], response.json()["previous_hash"]) == (schema_hash, schema_hash)
    assert await _read_staged_id(db=db) == staged_id


async def test_schema_load_with_force_loads_the_schema_and_the_change_stays_staged(
    db: InfrahubDatabase,
    default_branch: Branch,
    authentication_base: Node,
    admin_headers: dict[str, str],
    prefect_test_fixture: None,
    workflow_local: WorkflowLocalExecution,
    client: TestClient,
) -> None:
    branch = await create_branch(branch_name=_STAGED_BRANCH, db=db)
    registry.branch[branch.name] = branch
    staged_id = await _stage_a_schema_change(db=db)

    with client:
        response = client.post(
            f"/api/schema/load?branch={_STAGED_BRANCH}&force=true",
            headers=admin_headers,
            json={"schemas": [_WIDGET_SCHEMA]},
        )

    assert response.status_code == 200
    stored_branch = await Branch.get_by_name(db=db, name=_STAGED_BRANCH)
    assert (await registry.schema.load_schema_from_db(db=db, branch=stored_branch)).has(name="TestingWidget")
    assert await _read_staged_id(db=db) == staged_id


_VIEW_BRANCH = "staged-view"
_VIEW_WIDGET_KIND = "TestingWidget"
_VIEW_WIDGET_NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
_VIEW_WIDGET_COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
_VIEW_ENDPOINTS = ["/api/schema", "/api/schema/summary", f"/api/schema/{_VIEW_WIDGET_KIND}"]
_ADD_FINISH = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=_VIEW_WIDGET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="finish",
    value={"name": "finish", "kind": "Text", "optional": True},
)
_RELABEL_COLOR_FROM_SHADE = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=_VIEW_WIDGET_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="color",
    property_name="label",
    value="Paint",
    previous_value="Shade",
)
_REMOVE_WIDGET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=_VIEW_WIDGET_KIND, node_type=SchemaOperationNodeType.NODE
)
_ADD_RACK = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=_VIEW_WIDGET_KIND,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="rack",
    value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
)


@pytest.fixture
async def staged_view_branch(
    db: InfrahubDatabase, default_branch: Branch, authentication_base: Node
) -> AsyncGenerator[Branch]:
    """A branch created from a stored default branch schema with the widget kind; its staged schema leaves the cache afterwards."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(
        db=db, branch=default_branch, schema_file=widget_file([_VIEW_WIDGET_NAME, _VIEW_WIDGET_COLOR])
    )
    branch = await create_branch(branch_name=_VIEW_BRANCH, db=db)
    registry.branch[branch.name] = branch
    yield branch
    get_staged_schema_cache().clear(branch=_VIEW_BRANCH)


async def _stage_on_view_branch(db: InfrahubDatabase, operations: list[SchemaOperation]) -> None:
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=_VIEW_BRANCH, operations=operations, at=Timestamp(), user_id=_STAGING_ACCOUNT_ID
    )
    assert staged is not None


def _widget_attribute_names(schema: dict[str, Any]) -> list[str]:
    [widget] = [node for node in schema["nodes"] if node["kind"] == _VIEW_WIDGET_KIND]
    return sorted(attribute["name"] for attribute in widget["attributes"])


async def test_schema_read_endpoints_with_staged_return_the_schema_that_the_staged_change_would_produce(
    db: InfrahubDatabase, staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    await _stage_on_view_branch(db=db, operations=[_ADD_FINISH])

    with client:
        responses = {
            (endpoint, staged): client.get(f"{endpoint}?branch={_VIEW_BRANCH}&staged={staged}", headers=admin_headers)
            for endpoint in _VIEW_ENDPOINTS
            for staged in ("true", "false")
        }

    assert {key: response.status_code for key, response in responses.items()} == dict.fromkeys(responses, 200)
    schema, current_schema = (responses["/api/schema", staged].json() for staged in ("true", "false"))
    summary, current_summary = (responses["/api/schema/summary", staged].json() for staged in ("true", "false"))
    widget, current_widget = (
        responses[f"/api/schema/{_VIEW_WIDGET_KIND}", staged].json() for staged in ("true", "false")
    )
    assert (_widget_attribute_names(schema), _widget_attribute_names(current_schema)) == (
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
    assert summary["nodes"][_VIEW_WIDGET_KIND] == widget["hash"]
    assert current_summary["nodes"][_VIEW_WIDGET_KIND] == current_widget["hash"]
    assert widget["hash"] != current_widget["hash"]
    assert current_schema["main"] == registry.schema.get_schema_branch(name=_VIEW_BRANCH).get_hash()


async def test_schema_read_endpoints_with_staged_refuse_a_branch_without_a_staged_change(
    staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    with client:
        responses = [
            client.get(f"{endpoint}?branch={_VIEW_BRANCH}&staged=true", headers=admin_headers)
            for endpoint in _VIEW_ENDPOINTS
        ]

    expected_body = {
        "data": None,
        "errors": [{"message": f"No schema change is staged on branch '{_VIEW_BRANCH}'.", "extensions": {"code": 404}}],
    }
    assert [(response.status_code, response.json()) for response in responses] == [(404, expected_body)] * 3


async def test_schema_kind_with_staged_refuses_a_kind_that_the_staged_schema_does_not_have(
    db: InfrahubDatabase, staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    await _stage_on_view_branch(db=db, operations=[_ADD_FINISH])

    with client:
        response = client.get(f"/api/schema/TestingGadget?branch={_VIEW_BRANCH}&staged=true", headers=admin_headers)

    assert (response.status_code, response.json()) == (
        422,
        {
            "data": None,
            "errors": [
                {"message": "Unable to find the schema 'TestingGadget' in the registry", "extensions": {"code": 422}}
            ],
        },
    )


async def test_schema_kind_with_staged_refuses_a_kind_that_the_staged_change_removes_as_an_unknown_kind(
    db: InfrahubDatabase, staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    await _stage_on_view_branch(db=db, operations=[_REMOVE_WIDGET])

    with client:
        staged = client.get(f"/api/schema/{_VIEW_WIDGET_KIND}?branch={_VIEW_BRANCH}&staged=true", headers=admin_headers)
        current = client.get(f"/api/schema/{_VIEW_WIDGET_KIND}?branch={_VIEW_BRANCH}", headers=admin_headers)

    assert (staged.status_code, staged.json()) == (
        422,
        {
            "data": None,
            "errors": [
                {
                    "message": f"Unable to find the schema '{_VIEW_WIDGET_KIND}' in the registry",
                    "extensions": {"code": 422},
                }
            ],
        },
    )
    assert current.status_code == 200


async def test_schema_read_endpoints_with_staged_refuse_an_operation_that_no_longer_fits_with_its_position_and_current_value(
    db: InfrahubDatabase, staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    await _stage_on_view_branch(db=db, operations=[_ADD_FINISH, _RELABEL_COLOR_FROM_SHADE])

    with client:
        responses = [
            client.get(f"{endpoint}?branch={_VIEW_BRANCH}&staged=true", headers=admin_headers)
            for endpoint in _VIEW_ENDPOINTS
        ]

    expected_body = {
        "data": None,
        "errors": [
            {
                "message": f"The operation at position 1 of the schema change staged on branch '{_VIEW_BRANCH}' no "
                "longer fits the schema of the branch (value_changed). Stage the file again against the current schema "
                "of the branch, or discard the staged schema change.",
                "extensions": {"code": 422, "position": 1, "reason": "value_changed", "current_value": "Color"},
            }
        ],
    }
    assert [(response.status_code, response.json()) for response in responses] == [(422, expected_body)] * 3


async def test_schema_read_endpoints_with_staged_refuse_a_change_that_produces_a_schema_that_is_not_valid(
    db: InfrahubDatabase, staged_view_branch: Branch, admin_headers: dict[str, str], client: TestClient
) -> None:
    await _stage_on_view_branch(db=db, operations=[_ADD_RACK])

    with client:
        responses = [
            client.get(f"{endpoint}?branch={_VIEW_BRANCH}&staged=true", headers=admin_headers)
            for endpoint in _VIEW_ENDPOINTS
        ]

    expected_body = {
        "data": None,
        "errors": [
            {
                "message": f"The schema change staged on branch '{_VIEW_BRANCH}' would produce a schema that is not "
                "valid: Unable to find the schema 'TestingRack' in the registry. Stage the file again against the "
                "current schema of the branch, or discard the staged schema change.",
                "extensions": {"code": 422},
            }
        ],
    }
    assert [(response.status_code, response.json()) for response in responses] == [(422, expected_body)] * 3


@pytest.mark.parametrize("allow_anonymous_access", [False, True])
async def test_schema_read_endpoints_with_staged_keep_the_anonymous_access_rule(
    db: InfrahubDatabase,
    staged_view_branch: Branch,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    allow_anonymous_access: bool,
) -> None:
    monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", allow_anonymous_access)
    await _stage_on_view_branch(db=db, operations=[_ADD_FINISH])

    with client:
        statuses = [
            client.get(f"{endpoint}?branch={_VIEW_BRANCH}&staged=true").status_code for endpoint in _VIEW_ENDPOINTS
        ]

    assert statuses == [200 if allow_anonymous_access else 401] * 3
