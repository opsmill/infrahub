from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from tests.helpers.ownership import create, create_groups, read_node, run

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_SCHEMA = SchemaRoot(
    nodes=[
        NodeSchema(
            name="Widget",
            namespace="Test",
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
        )
    ]
)

DESCRIPTION = "description { value is_from_profile sources { id } }"

CREATE_PROFILE = """
mutation($name: String!, $description: String) {
    ProfileTestWidgetCreate(data: {profile_name: {value: $name}, description: {value: $description}}) {
        object { id }
    }
}
"""

CREATE_WIDGET = """
mutation($name: String!, $profile: String!) {
    TestWidgetCreate(data: {name: {value: $name}, profiles: {peers: [{id: $profile}]}}) { object { id } }
}
"""

UPDATE_WIDGET = """
mutation($id: String!, $description: TextAttributeUpdate) {
    TestWidgetUpdate(data: {id: $id, description: $description}) { object { %(description)s } }
}
""" % {"description": DESCRIPTION}

READ_WIDGET = """
query($ids: [ID]) {
    TestWidget(ids: $ids) { edges { node { %(description)s } } }
}
""" % {"description": DESCRIPTION}


async def test_update_response_gives_the_profile_mark_of_the_next_read(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
) -> None:
    registry.schema.register_schema(schema=WIDGET_SCHEMA, branch=default_branch.name)
    default_branch.update_schema_hash()
    group_id = (await create_groups(db=db, names=("security",)))["security"]
    profile_id = await create(
        db,
        default_branch,
        CREATE_PROFILE,
        "ProfileTestWidget",
        session=session_admin,
        name="profile-p",
        description="P",
    )
    widget_id = await create(
        db, default_branch, CREATE_WIDGET, "TestWidget", session=session_admin, name="widget", profile=profile_id
    )

    response = await run(
        db=db,
        branch=default_branch,
        query=UPDATE_WIDGET,
        session=session_admin,
        variables={"id": widget_id, "description": {"sources": [{"id": group_id}]}},
    )
    read = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert read["description"] == {"value": "P", "is_from_profile": False, "sources": [{"id": group_id}]}
    assert response["TestWidgetUpdate"]["object"]["description"] == read["description"]
