from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import (
    GlobalPermissions,
    InfrahubKind,
    PermissionAction,
    PermissionDecision,
    RelationshipCardinality,
)
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.ipam import BuiltinIPPrefix
from infrahub.core.node.permissions import CoreGlobalPermission, CoreObjectPermission
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from collections.abc import Generator

    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

PREFIX_KIND = "TestPrefix"
RACK_KIND = "TestRack"
PREFIX_VALUES = {
    "netmask": {"value": "255.255.255.0"},
    "hostmask": {"value": "0.0.0.255"},
    "network_address": {"value": "192.0.2.0"},
    "broadcast_address": {"value": "192.0.2.255"},
}

RACK_WITH_PREFIXES_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(name="Prefix", namespace="Test", inherit_from=[InfrahubKind.LINEAGESOURCE, InfrahubKind.IPPREFIX]),
        NodeSchema(
            name="Rack",
            namespace="Test",
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
            relationships=[
                RelationshipSchema(
                    name="subnet",
                    peer=PREFIX_KIND,
                    identifier="rack__subnet",
                    cardinality=RelationshipCardinality.ONE,
                    optional=True,
                ),
                RelationshipSchema(
                    name="subnets",
                    peer=PREFIX_KIND,
                    identifier="rack__subnets",
                    cardinality=RelationshipCardinality.MANY,
                    optional=True,
                ),
            ],
        ),
    ]
)


async def _execute_with_errors(db: InfrahubDatabase, branch: Branch, query: str) -> ExecutionResult:
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch)
    return await graphql(schema=gql_params.schema, source=query, context_value=gql_params.context, variable_values={})


async def _execute(db: InfrahubDatabase, branch: Branch, query: str) -> dict[str, Any]:
    result = await _execute_with_errors(db=db, branch=branch, query=query)
    assert result.errors is None
    assert result.data
    return result.data


@pytest.fixture(scope="class")
def node_classes(default_branch_scope_class: Branch) -> Generator[None]:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setitem(registry.node, InfrahubKind.IPPREFIX, BuiltinIPPrefix)
        monkeypatch.setitem(registry.node, InfrahubKind.GLOBALPERMISSION, CoreGlobalPermission)
        monkeypatch.setitem(registry.node, InfrahubKind.OBJECTPERMISSION, CoreObjectPermission)
        yield


class TestComputedFieldsOfAnIPPrefix:
    @pytest.fixture(scope="class")
    async def rack(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        default_ipnamespace_scope_class: Node | None,
        node_classes: None,
    ) -> Node:
        registry.schema.register_schema(schema=RACK_WITH_PREFIXES_SCHEMA, branch=default_branch_scope_class.name)
        prefix = await Node.init(db=db, schema=PREFIX_KIND)
        await prefix.new(db=db, prefix="192.0.2.0/24")
        await prefix.save(db=db)
        rack = await Node.init(db=db, schema=RACK_KIND)
        peer = {"id": prefix.id, "_relation__source": prefix.id}
        await rack.new(db=db, name={"value": "rack1", "source": prefix.id}, subnet=peer, subnets=[peer])
        await rack.save(db=db)
        return rack

    @pytest.mark.parametrize("field", [pytest.param(field, id=field) for field in PREFIX_VALUES])
    async def test_each_field_has_a_value_when_the_prefix_is_not_selected(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rack: Node, field: str
    ) -> None:
        selection = f"{field} {{ value }}"
        source = f"source {{ ... on {PREFIX_KIND} {{ {selection} }} }}"

        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            query=f"""
            query {{
                {PREFIX_KIND} {{ edges {{ node {{ {selection} }} }} }}
                {InfrahubKind.IPPREFIX} {{ edges {{ node {{ {selection} }} }} }}
                {RACK_KIND} {{
                    edges {{
                        node {{
                            name {{ {source} }}
                            subnet {{ node {{ {selection} }} }}
                            subnet_with_properties: subnet {{ node {{ {selection} }} properties {{ {source} }} }}
                            subnets {{ edges {{ node {{ {selection} }} }} }}
                            subnets_with_properties: subnets {{
                                edges {{ node {{ {selection} }} properties {{ {source} }} }}
                            }}
                            subnets_with_limit: subnets(limit: 1) {{ edges {{ node {{ {selection} }} }} }}
                        }}
                    }}
                }}
            }}
            """,
        )

        prefix = {field: PREFIX_VALUES[field]}
        edge = {"node": prefix}
        edge_with_properties = {"node": prefix, "properties": {"source": prefix}}
        assert data == {
            PREFIX_KIND: {"edges": [edge]},
            InfrahubKind.IPPREFIX: {"edges": [edge]},
            RACK_KIND: {
                "edges": [
                    {
                        "node": {
                            "name": {"source": prefix},
                            "subnet": edge,
                            "subnet_with_properties": edge_with_properties,
                            "subnets": {"edges": [edge]},
                            "subnets_with_properties": {"edges": [edge_with_properties]},
                            "subnets_with_limit": {"edges": [edge]},
                        }
                    }
                ]
            },
        }

    async def test_the_computed_fields_need_no_other_query(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rack: Node
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        query = "query { TestPrefix { edges { node { %s } } } }"

        await _execute(
            db=counting_db, branch=default_branch_scope_class, query=query % "member_type { value } prefix { value }"
        )
        queries_with_prefix = dict(counting_db.query_counts)
        counting_db.reset_counts()
        await _execute(db=counting_db, branch=default_branch_scope_class, query=query % "netmask { value }")

        assert dict(counting_db.query_counts) == queries_with_prefix


class TestIdentifierOfAPermission:
    @pytest.fixture(scope="class")
    async def permissions(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        node_classes: None,
    ) -> None:
        """Create three permissions of each kind.

        The stored display label of the first one was changed. The second one has no stored label. The third one has an
        action that the schema does not allow.
        """
        for kind, values, actions in (
            (
                InfrahubKind.GLOBALPERMISSION,
                {},
                (GlobalPermissions.MERGE_BRANCH, GlobalPermissions.MANAGE_ACCOUNTS, GlobalPermissions.MANAGE_SCHEMA),
            ),
            (
                InfrahubKind.OBJECTPERMISSION,
                {"namespace": "Test", "name": "Rack"},
                (PermissionAction.VIEW, PermissionAction.UPDATE, PermissionAction.CREATE),
            ),
        ):
            permissions: list[Node] = []
            for action in actions:
                permission = await Node.init(db=db, schema=kind)
                await permission.new(db=db, action=action.value, decision=PermissionDecision.ALLOW_ALL.value, **values)
                await permission.save(db=db)
                permissions.append(permission)
            with_changed_label, without_label, with_removed_action = permissions

            permission = await NodeManager.get_one(db=db, id=with_changed_label.id, raise_on_error=True)
            await permission.set_display_label(value="changed label")
            await permission.save(db=db, fields=["display_label"])
            await db.execute_query(
                query="""
                MATCH (:Node {uuid: $permission_id})-[r:HAS_ATTRIBUTE]->(:Attribute {name: "display_label"})
                DELETE r
                """,
                params={"permission_id": without_label.id},
            )
            await db.execute_query(
                query="""
                MATCH (:Node {uuid: $permission_id})-[:HAS_ATTRIBUTE]->(attribute:Attribute {name: "action"})
                MATCH (attribute)-[r:HAS_VALUE]->(value:AttributeValue)
                CREATE (removed:AttributeValue) SET removed = properties(value), removed.value = "removed_action"
                CREATE (attribute)-[new:HAS_VALUE]->(removed) SET new = properties(r)
                DELETE r
                """,
                params={"permission_id": with_removed_action.id},
            )

    @pytest.mark.parametrize(
        ("kind", "identifiers"),
        [
            pytest.param(
                InfrahubKind.GLOBALPERMISSION,
                ["changed label", "global:manage_accounts:allow_all", "global:manage_schema:allow_all"],
                id="global_permission",
            ),
            pytest.param(
                InfrahubKind.OBJECTPERMISSION,
                ["changed label", "object:Test:Rack:create:allow_all", "object:Test:Rack:update:allow_all"],
                id="object_permission",
            ),
        ],
    )
    async def test_the_identifier_is_the_display_label_when_nothing_else_is_selected(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        permissions: None,
        kind: str,
        identifiers: list[str],
    ) -> None:
        data = await _execute(
            db=db,
            branch=default_branch_scope_class,
            query=f"query {{ {kind} {{ edges {{ node {{ identifier {{ value }} }} }} }} }}",
        )

        assert sorted(edge["node"]["identifier"]["value"] for edge in data[kind]["edges"]) == identifiers

    @pytest.mark.parametrize("kind", [InfrahubKind.GLOBALPERMISSION, InfrahubKind.OBJECTPERMISSION])
    async def test_a_selected_value_that_the_schema_does_not_allow_gives_an_error(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, permissions: None, kind: str
    ) -> None:
        result = await _execute_with_errors(
            db=db,
            branch=default_branch_scope_class,
            query=f"query {{ {kind} {{ edges {{ node {{ identifier {{ value }} action {{ value }} }} }} }} }}",
        )

        assert result.errors is not None
        assert len(result.errors) == 1
        assert result.errors[0].message.startswith("removed_action must be one of")
