from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import BranchSupportType
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import create, run

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

# The template of a kind has the branch support of the kind, so only the template of a branch-aware kind can be a
# source that a branch alone holds.
BOX_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="SharedBox",
            namespace="Test",
            branch=BranchSupportType.AGNOSTIC,
            generate_template=True,
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
        ),
        NodeSchema(
            name="LocalBox",
            namespace="Test",
            generate_template=True,
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        ),
    ]
)

CREATE_SHARED_TEMPLATE = """
mutation($name: String!, $metadata: NodeMetadataInput) {
    TemplateTestSharedBoxCreate(
        data: {template_name: {value: $name}, description: {value: "T"}, node_metadata: $metadata}
    ) { object { id } }
}
"""

UPDATE_SHARED_TEMPLATE = """
mutation($id: String!, $metadata: NodeMetadataInput) {
    TemplateTestSharedBoxUpdate(data: {id: $id, node_metadata: $metadata}) { ok }
}
"""

CREATE_SHARED_BOX = """
mutation($name: String!, $template: String!) {
    TestSharedBoxCreate(data: {name: {value: $name}, object_template: {peer: {id: $template}}}) { object { id } }
}
"""

READ_SHARED_BOX = """
query($ids: [ID]) {
    TestSharedBox(ids: $ids) {
        edges { node { description { value sources { id } } } node_metadata { sources { id } } }
    }
}
"""


async def _errors(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, query: str, variables: dict[str, Any]
) -> list[str]:
    service = await InfrahubServices.new(workflow=WorkflowLocalExecution())
    result = await graphql_query(
        query=query, db=db, branch=branch, variables=variables, service=service, account_session=session
    )
    return [error.message for error in result.errors or []]


@pytest.mark.parametrize("field", [None, "description"], ids=["node", "attribute"])
async def test_template_of_a_branch_agnostic_kind_cannot_give_a_source_that_only_a_branch_holds(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    field: str | None,
) -> None:
    registry.schema.register_schema(schema=BOX_SCHEMA, branch=default_branch.name)
    default_branch.update_schema_hash()
    template_id = await create(
        db, default_branch, CREATE_SHARED_TEMPLATE, "TemplateTestSharedBox", session=session_admin, name="shared"
    )
    branch = await create_branch(db=db, branch_name="feat-branch-only-template")
    source = await Node.init(db=db, schema="TemplateTestLocalBox", branch=branch)
    await source.new(db=db, template_name="branch-only")
    await source.save(db=db)
    if field is None:
        metadata, path = {"target_sources": [{"id": source.id}]}, "node_metadata.target_sources"
    else:
        metadata = {"target_field_sources": [{"field": field, "sources": [{"id": source.id}]}]}
        path = "node_metadata.target_field_sources.sources"

    created = await _errors(
        db, branch, session_admin, CREATE_SHARED_TEMPLATE, {"name": "shared-of-a-branch", "metadata": metadata}
    )
    updated = await _errors(
        db, branch, session_admin, UPDATE_SHARED_TEMPLATE, {"id": template_id, "metadata": metadata}
    )
    box_id = await create(
        db, branch, CREATE_SHARED_BOX, "TestSharedBox", session=session_admin, name="box", template=template_id
    )

    refusal = [f"Source not found on the default branch: {source.id} at {path}"]
    assert created == refusal
    assert updated == refusal
    for read_branch in (default_branch, branch):
        data = await run(db=db, branch=read_branch, query=READ_SHARED_BOX, variables={"ids": [box_id]})
        assert data["TestSharedBox"]["edges"] == [
            {
                "node": {"description": {"value": "T", "sources": [{"id": template_id}]}},
                "node_metadata": {"sources": []},
            }
        ]
