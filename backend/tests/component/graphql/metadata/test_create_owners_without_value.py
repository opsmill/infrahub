from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from tests.helpers.number_pool import add_pool_range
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
            generate_template=True,
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="description", kind="Text", optional=True),
                AttributeSchema(name="slot", kind="Number", optional=True),
                AttributeSchema(name="color", kind="Text", optional=True, default_value="grey"),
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

CREATE_TEMPLATE_WITH_SOURCES = """
mutation($name: String!, $description: String, $source: String!) {
    TemplateTestWidgetCreate(
        data: {
            template_name: {value: $name}
            description: {value: $description}
            node_metadata: {target_field_sources: [{field: "description", sources: [{id: $source}]}]}
        }
    ) { object { id } }
}
"""

CREATE_WIDGET_WITH_PROFILE = """
mutation($name: String!, $profile: String!, $description: TextAttributeCreate) {
    TestWidgetCreate(data: {name: {value: $name}, profiles: {peers: [{id: $profile}]}, description: $description}) {
        object { id }
    }
}
"""

CREATE_WIDGET_FROM_TEMPLATE = """
mutation($name: String!, $template: String!, $description: TextAttributeCreate) {
    TestWidgetCreate(
        data: {name: {value: $name}, object_template: {peer: {id: $template}}, description: $description}
    ) { object { id } }
}
"""

CREATE_POOLED_TEMPLATE = """
mutation($name: String!, $pool: String!) {
    TemplateTestWidgetCreate(data: {template_name: {value: $name}, slot_from_resource_pool: {peer: {id: $pool}}}) {
        object { id }
    }
}
"""

CREATE_WIDGET_WITH_SLOT_FROM_TEMPLATE = """
mutation($name: String!, $template: String!, $slot: NumberAttributeCreate) {
    TestWidgetCreate(data: {name: {value: $name}, object_template: {peer: {id: $template}}, slot: $slot}) {
        object { id }
    }
}
"""

READ_WIDGET_SLOT = """
query($ids: [ID]) {
    TestWidget(ids: $ids) { edges { node { slot { value ownership { owners { id } } } } } }
}
"""

CREATE_COLOR_TEMPLATE = """
mutation($name: String!, $color: String!) {
    TemplateTestWidgetCreate(data: {template_name: {value: $name}, color: {value: $color}}) { object { id } }
}
"""

UPSERT_WIDGET_WITH_COLOR_FROM_TEMPLATE = """
mutation($name: String!, $template: String!, $color: TextAttributeUpdate) {
    TestWidgetUpsert(data: {name: {value: $name}, object_template: {peer: {id: $template}}, color: $color}) {
        object { id }
    }
}
"""

READ_WIDGET_COLOR = """
query($ids: [ID]) {
    TestWidget(ids: $ids) { edges { node { color { value is_default } } } }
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


async def test_owners_without_value_on_create_take_the_sources_that_the_object_template_gives(
    db: InfrahubDatabase, default_branch: Branch, group_id: str, session_admin: AccountSession
) -> None:
    source_id = (await create_groups(db=db, names=("network",)))["network"]
    template_id = await create(
        db,
        default_branch,
        CREATE_TEMPLATE_WITH_SOURCES,
        "TemplateTestWidget",
        session=session_admin,
        name="template-with-sources",
        description="T",
        source=source_id,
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
    assert sorted(source["id"] for source in widget["description"]["sources"]) == sorted([source_id, template_id])


async def test_owners_without_value_on_create_leave_the_value_to_the_pool_of_the_object_template(
    db: InfrahubDatabase,
    default_branch: Branch,
    group_id: str,
    session_admin: AccountSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(registry.node, InfrahubKind.NUMBERPOOL, CoreNumberPool)
    pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await pool.new(db=db, name="slot-pool", node="TestWidget", node_attribute="slot", start_range=5, end_range=9)
    await pool.save(db=db)
    await add_pool_range(db=db, pool=pool, start=5, end=9)
    template_id = await create(
        db,
        default_branch,
        CREATE_POOLED_TEMPLATE,
        "TemplateTestWidget",
        session=session_admin,
        name="template-pooled",
        pool=pool.id,
    )
    widget_id = await create(
        db,
        default_branch,
        CREATE_WIDGET_WITH_SLOT_FROM_TEMPLATE,
        "TestWidget",
        session=session_admin,
        name="widget",
        template=template_id,
        slot={"owners": [{"id": group_id}]},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET_SLOT, kind="TestWidget", node_id=widget_id)

    assert widget["slot"] == {"value": 5, "ownership": {"owners": [{"id": group_id}]}}


async def test_is_default_on_create_keeps_the_schema_default_over_the_object_template(
    db: InfrahubDatabase, default_branch: Branch, group_id: str, session_admin: AccountSession
) -> None:
    template_id = await create(
        db,
        default_branch,
        CREATE_COLOR_TEMPLATE,
        "TemplateTestWidget",
        session=session_admin,
        name="template-red",
        color="red",
    )
    data = await run(
        db=db,
        branch=default_branch,
        query=UPSERT_WIDGET_WITH_COLOR_FROM_TEMPLATE,
        session=session_admin,
        variables={"name": "widget", "template": template_id, "color": {"is_default": True}},
    )
    widget_id = data["TestWidgetUpsert"]["object"]["id"]

    widget = await read_node(
        db=db, branch=default_branch, query=READ_WIDGET_COLOR, kind="TestWidget", node_id=widget_id
    )

    assert widget["color"] == {"value": "grey", "is_default": True}


async def test_deprecated_source_without_value_on_create_keeps_the_given_source_over_the_profile(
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
        description={"source": group_id},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert widget["description"] == {"value": None, "is_from_profile": False, "sources": [{"id": group_id}]}


async def test_deprecated_source_without_value_on_create_keeps_the_given_source_over_the_object_template(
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
        description={"source": group_id},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert widget["description"] == {"value": None, "is_from_profile": False, "sources": [{"id": group_id}]}


async def test_deprecated_owner_without_value_on_create_does_not_leave_the_value_to_the_profile(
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
        description={"owner": group_id},
    )

    widget = await read_node(db=db, branch=default_branch, query=READ_WIDGET, kind="TestWidget", node_id=widget_id)

    assert widget["description"] == {"value": None, "is_from_profile": False, "sources": []}
