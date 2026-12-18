from __future__ import annotations

from typing import TYPE_CHECKING

from graphql import GraphQLObjectType

from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.graphql.initialization import prepare_graphql_params
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

# Node kinds whose names equal the report types without their prefix.
AFFECTED_NODE = NodeSchema(
    name="Node",
    namespace="Affected",
    default_filter="name__value",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)
NODE_MUTATION_ACTION = NodeSchema(
    name="MutationAction",
    namespace="Node",
    default_filter="name__value",
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
)


async def test_report_types_do_not_collide_with_node_kinds_of_the_same_name(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[AFFECTED_NODE, NODE_MUTATION_ACTION]))

    gql_params = await prepare_graphql_params(db=db, branch=default_branch)

    affected_node_type = gql_params.schema.get_type("AffectedNode")
    node_mutation_action_type = gql_params.schema.get_type("NodeMutationAction")
    create_payload = gql_params.schema.get_type("AffectedNodeCreate")
    assert isinstance(affected_node_type, GraphQLObjectType)
    assert isinstance(node_mutation_action_type, GraphQLObjectType)
    assert isinstance(create_payload, GraphQLObjectType)
    assert str(create_payload.fields["action"].type) == "InfrahubNodeMutationAction"
    assert str(create_payload.fields["affected_nodes"].type) == "[InfrahubAffectedNode!]!"
