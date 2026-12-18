from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from tests.helpers.ownership import create, create_groups, read_node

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
            generate_template=True,
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
            ],
        )
    ]
)

CREATE_PROFILE = """
mutation($name: String!, $description: String) {
    ProfileTestWidgetCreate(data: {profile_name: {value: $name}, description: {value: $description}}) {
        object { id }
    }
}
"""

CREATE_TEMPLATE = """
mutation($name: String!, $description: String) {
    TemplateTestWidgetCreate(data: {template_name: {value: $name}, description: {value: $description}}) {
        object { id }
    }
}
"""

CREATE_WIDGET_WITH_PROFILE = """
mutation($name: String!, $profile: String!, $description: TextAttributeCreate) {
    TestWidgetCreate(data: {name: {value: $name}, profiles: [{id: $profile}], description: $description}) {
        object { id }
    }
}
"""

CREATE_WIDGET_FROM_TEMPLATE = """
mutation($name: String!, $template: String!, $description: TextAttributeCreate) {
    TestWidgetCreate(data: {name: {value: $name}, object_template: {id: $template}, description: $description}) {
        object { id }
    }
}
"""

READ_WIDGET = """
query($ids: [ID]) {
    TestWidget(ids: $ids) { edges { node { description { value is_from_profile sources { id } } } } }
}
"""


@pytest.fixture
async def group_id(db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch) -> str:
    registry.schema.register_schema(schema=WIDGET_SCHEMA, branch=default_branch.name)
    default_branch.update_schema_hash()
    return (await create_groups(db=db, names=("security",)))["security"]


async def test_owners_without_value_on_create_leave_the_value_to_the_profile(
    db: InfrahubDatabase, default_branch: Branch, group_id: str, session_admin: AccountSession
) -> None:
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
        db,
        default_branch,
        CREATE_WIDGET_WITH_PROFILE,
        "TestWidget",
        session=session_admin,
        name="widget",
        profile=profile_id,
        description={"owners": [{"id": group_id}]},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert widget["description"] == {"value": "P", "is_from_profile": True, "sources": [{"id": profile_id}]}


async def test_owners_without_value_on_create_leave_the_value_to_the_object_template(
    db: InfrahubDatabase, default_branch: Branch, group_id: str, session_admin: AccountSession
) -> None:
    template_id = await create(
        db,
        default_branch,
        CREATE_TEMPLATE,
        "TemplateTestWidget",
        session=session_admin,
        name="template-t",
        description="T",
    )
    widget_id = await create(
        db,
        default_branch,
        CREATE_WIDGET_FROM_TEMPLATE,
        "TestWidget",
        session=session_admin,
        name="widget",
        template=template_id,
        description={"owners": [{"id": group_id}]},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert widget["description"]["value"] == "T"
