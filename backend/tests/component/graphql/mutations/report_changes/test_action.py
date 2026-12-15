from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions
from tests.helpers.schema import COLOR, TSHIRT, load_schema

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent

CREATE_COLOR = """
mutation CreateColor($name: String!, $description: String!) {
    TestingColorCreate(data: {name: {value: $name}, description: {value: $description}}) {
        ok
        action
    }
}
"""

UPSERT_COLOR = """
mutation UpsertColor($name: String!, $description: String!) {
    TestingColorUpsert(data: {name: {value: $name}, description: {value: $description}}) {
        ok
        action
    }
}
"""

UPDATE_COLOR = """
mutation UpdateColor($id: String!, $description: String!) {
    TestingColorUpdate(data: {id: $id, description: {value: $description}}) {
        ok
        action
    }
}
"""

DELETE_COLOR_WITH_ACTION = """
mutation DeleteColor($id: String!) {
    TestingColorDelete(data: {id: $id}) {
        ok
        action
    }
}
"""

ADD_MEMBERS = """
mutation AddMembers($id: String!, $members: [RelatedNodeInput]!) {
    RelationshipAdd(data: {id: $id, name: "members", nodes: $members}) {
        ok
        action
    }
}
"""

REMOVE_MEMBERS = """
mutation RemoveMembers($id: String!, $members: [RelatedNodeInput]!) {
    RelationshipRemove(data: {id: $id, name: "members", nodes: $members}) {
        ok
        action
    }
}
"""

UPDATE_DISPLAY_LABEL = """
mutation UpdateDisplayLabel($id: String!, $kind: String!, $value: String!) {
    InfrahubUpdateDisplayLabel(data: {id: $id, kind: $kind, value: $value}) {
        ok
        action
    }
}
"""

UPDATE_HFID = """
mutation UpdateHFID($id: String!, $kind: String!, $value: [String!]!) {
    InfrahubUpdateHFID(data: {id: $id, kind: $kind, value: $value}) {
        ok
        action
    }
}
"""

UPDATE_COMPUTED_ATTRIBUTE = """
mutation UpdateComputed($id: String!, $kind: String!, $attribute: String!, $value: String!) {
    InfrahubUpdateComputedAttribute(data: {id: $id, kind: $kind, attribute: $attribute, value: $value}) {
        ok
        action
    }
}
"""

USER_BRANCH_NAME = "report-changes"


@pytest.fixture
async def color_tshirt_schema(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[COLOR, TSHIRT]))


async def run_mutation(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    source: str,
    variables: dict[str, Any],
) -> tuple[dict[str, Any], list[InfrahubEvent]]:
    """Run one mutation and return its data and the events it sent."""
    memory_event = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=memory_event)
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=account_session)
    result = await graphql(
        schema=gql_params.schema,
        source=source,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )
    assert result.errors is None
    assert result.data
    assert gql_params.context.background
    await gql_params.context.background()
    return result.data, memory_event.events


def node_mutation_events(events: list[InfrahubEvent]) -> list[InfrahubEvent]:
    return [event for event in events if isinstance(event, NodeMutatedEvent)]


async def target_branch(db: InfrahubDatabase, default_branch: Branch, on_user_branch: bool) -> Branch:
    if on_user_branch:
        return await create_branch(db=db, branch_name=USER_BRANCH_NAME)
    return default_branch


async def create_color(db: InfrahubDatabase, name: str, description: str) -> Node:
    color = await Node.init(db=db, schema=COLOR.kind)
    await color.new(db=db, name=name, description=description)
    await color.save(db=db)
    return color


async def test_create_reports_created(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    session_first_account: AccountSession,
) -> None:
    data, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=CREATE_COLOR,
        variables={"name": "Blue", "description": "A vibrant blue"},
    )

    assert data["TestingColorCreate"]["action"] == "CREATED"


@pytest.mark.parametrize("on_user_branch", [False, True], ids=["default_branch", "user_branch"])
async def test_same_upsert_sent_twice_reports_created_then_unchanged(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    session_first_account: AccountSession,
    on_user_branch: bool,
) -> None:
    branch = await target_branch(db=db, default_branch=default_branch, on_user_branch=on_user_branch)
    variables = {"name": "Blue", "description": "A vibrant blue"}

    first, _ = await run_mutation(
        db=db, branch=branch, account_session=session_first_account, source=UPSERT_COLOR, variables=variables
    )
    second, second_events = await run_mutation(
        db=db, branch=branch, account_session=session_first_account, source=UPSERT_COLOR, variables=variables
    )

    assert first["TestingColorUpsert"]["action"] == "CREATED"
    assert second["TestingColorUpsert"]["action"] == "UNCHANGED"
    assert node_mutation_events(events=second_events) == []


@pytest.mark.parametrize("on_user_branch", [False, True], ids=["default_branch", "user_branch"])
async def test_upsert_of_an_existing_node_with_a_new_description_reports_updated(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    session_first_account: AccountSession,
    on_user_branch: bool,
) -> None:
    await create_color(db=db, name="Blue", description="A vibrant blue")
    branch = await target_branch(db=db, default_branch=default_branch, on_user_branch=on_user_branch)

    data, _ = await run_mutation(
        db=db,
        branch=branch,
        account_session=session_first_account,
        source=UPSERT_COLOR,
        variables={"name": "Blue", "description": "A deep blue"},
    )

    assert data["TestingColorUpsert"]["action"] == "UPDATED"


@pytest.mark.parametrize("on_user_branch", [False, True], ids=["default_branch", "user_branch"])
async def test_same_update_sent_twice_reports_updated_then_unchanged(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    session_first_account: AccountSession,
    on_user_branch: bool,
) -> None:
    color = await create_color(db=db, name="Blue", description="A vibrant blue")
    branch = await target_branch(db=db, default_branch=default_branch, on_user_branch=on_user_branch)
    variables = {"id": color.get_id(), "description": "A deep blue"}

    first, _ = await run_mutation(
        db=db, branch=branch, account_session=session_first_account, source=UPDATE_COLOR, variables=variables
    )
    second, second_events = await run_mutation(
        db=db, branch=branch, account_session=session_first_account, source=UPDATE_COLOR, variables=variables
    )

    assert first["TestingColorUpdate"]["action"] == "UPDATED"
    assert second["TestingColorUpdate"]["action"] == "UNCHANGED"
    assert node_mutation_events(events=second_events) == []


async def grant_group_membership_update(account: Node, db: InfrahubDatabase) -> None:
    await define_permissions(
        account=account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace=namespace,
                name=name,
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
            for namespace, name in (("Core", "StandardGroup"), (COLOR.namespace, COLOR.name))
        ],
    )


async def test_same_relationship_add_sent_twice_reports_updated_then_unchanged(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
) -> None:
    await grant_group_membership_update(account=first_account, db=db)
    group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
    await group.new(db=db, name="palette")
    await group.save(db=db)
    blue = await create_color(db=db, name="Blue", description="A vibrant blue")
    red = await create_color(db=db, name="Red", description="A bright red")
    variables = {"id": group.get_id(), "members": [{"id": blue.get_id()}, {"id": red.get_id()}]}

    first, _ = await run_mutation(
        db=db, branch=default_branch, account_session=session_first_account, source=ADD_MEMBERS, variables=variables
    )
    second, _ = await run_mutation(
        db=db, branch=default_branch, account_session=session_first_account, source=ADD_MEMBERS, variables=variables
    )

    assert first["RelationshipAdd"]["action"] == "UPDATED"
    assert second["RelationshipAdd"]["action"] == "UNCHANGED"


async def test_relationship_remove_reports_updated_for_an_attached_peer_and_unchanged_for_a_peer_not_attached(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
) -> None:
    await grant_group_membership_update(account=first_account, db=db)
    blue = await create_color(db=db, name="Blue", description="A vibrant blue")
    red = await create_color(db=db, name="Red", description="A bright red")
    group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
    await group.new(db=db, name="palette", members=[blue])
    await group.save(db=db)

    attached, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=REMOVE_MEMBERS,
        variables={"id": group.get_id(), "members": [{"id": blue.get_id()}]},
    )
    not_attached, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=REMOVE_MEMBERS,
        variables={"id": group.get_id(), "members": [{"id": red.get_id()}]},
    )

    assert attached["RelationshipRemove"]["action"] == "UPDATED"
    assert not_attached["RelationshipRemove"]["action"] == "UNCHANGED"


async def grant_tshirt_update(account: Node, db: InfrahubDatabase) -> None:
    await define_permissions(
        account=account,
        db=db,
        global_permissions=[
            GlobalPermission(
                action=GlobalPermissions.UPDATE_OBJECT_HFID_DISPLAY_LABEL.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
        ],
        object_permissions=[
            ObjectPermission(
                namespace=TSHIRT.namespace,
                name=TSHIRT.name,
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            ),
        ],
    )


async def create_tshirt(db: InfrahubDatabase) -> Node:
    color = await create_color(db=db, name="Blue", description="A vibrant blue")
    tshirt = await Node.init(db=db, schema=TSHIRT.kind)
    await tshirt.new(db=db, name="Ocean", color=color)
    await tshirt.save(db=db)
    return tshirt


async def test_update_display_label_reports_updated_with_a_new_value_and_unchanged_with_the_stored_value(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
) -> None:
    await grant_tshirt_update(account=first_account, db=db)
    tshirt = await create_tshirt(db=db)
    variables = {"id": tshirt.get_id(), "kind": TSHIRT.kind, "value": "very-new-label"}

    new_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_DISPLAY_LABEL,
        variables=variables,
    )
    stored_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_DISPLAY_LABEL,
        variables=variables,
    )

    assert new_value["InfrahubUpdateDisplayLabel"]["action"] == "UPDATED"
    assert stored_value["InfrahubUpdateDisplayLabel"]["action"] == "UNCHANGED"


async def test_update_hfid_reports_updated_with_a_new_value_and_unchanged_with_the_stored_value(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
) -> None:
    await grant_tshirt_update(account=first_account, db=db)
    tshirt = await create_tshirt(db=db)
    variables = {"id": tshirt.get_id(), "kind": TSHIRT.kind, "value": ["Space"]}

    new_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_HFID,
        variables=variables,
    )
    stored_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_HFID,
        variables=variables,
    )

    assert new_value["InfrahubUpdateHFID"]["action"] == "UPDATED"
    assert stored_value["InfrahubUpdateHFID"]["action"] == "UNCHANGED"


async def test_update_computed_attribute_reports_updated_with_a_new_value_and_unchanged_with_the_stored_value(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
) -> None:
    await grant_tshirt_update(account=first_account, db=db)
    tshirt = await create_tshirt(db=db)
    variables = {
        "id": tshirt.get_id(),
        "kind": TSHIRT.kind,
        "attribute": "description",
        "value": "A Blue Ocean t-shirt. A vibrant blue - updated",
    }

    new_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_COMPUTED_ATTRIBUTE,
        variables=variables,
    )
    stored_value, _ = await run_mutation(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_COMPUTED_ATTRIBUTE,
        variables=variables,
    )

    assert new_value["InfrahubUpdateComputedAttribute"]["action"] == "UPDATED"
    assert stored_value["InfrahubUpdateComputedAttribute"]["action"] == "UNCHANGED"


async def test_delete_payload_has_no_action_field(
    db: InfrahubDatabase,
    default_branch: Branch,
    color_tshirt_schema: None,
    session_first_account: AccountSession,
) -> None:
    color = await create_color(db=db, name="Blue", description="A vibrant blue")
    gql_params = await prepare_graphql_params(db=db, branch=default_branch, account_session=session_first_account)

    result = await graphql(
        schema=gql_params.schema,
        source=DELETE_COLOR_WITH_ACTION,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"id": color.get_id()},
    )

    assert result.errors
    assert [error.message for error in result.errors] == ["Cannot query field 'action' on type 'TestingColorDelete'."]
