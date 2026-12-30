from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.schema import SchemaRoot
from tests.component.graphql.mutations.report_changes._schema import (
    LABEL,
    LABEL_KIND,
    PORT,
    ROUTER,
    ROUTER_KIND,
    SITE,
    SITE_KIND,
)
from tests.helpers.affected_nodes import expected_entries_from_events, response_entries, run_mutation_and_capture
from tests.helpers.nodes import create_node
from tests.helpers.permissions import define_permissions
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase

REPORT_FIELDS = "ok action affected_nodes { id kind action display_label hfid }"

RELATIONSHIP_MUTATION = """
mutation Relationship($id: String!, $name: String!, $nodes: [RelatedNodeInput]!) {
    MUTATION(data: {id: $id, name: $name, nodes: $nodes}) { SELECTION }
}
"""


def relationship_mutation(mutation: str) -> str:
    return RELATIONSHIP_MUTATION.replace("MUTATION", mutation).replace("SELECTION", REPORT_FIELDS)


@pytest.fixture
async def router_schema(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[ROUTER, PORT, SITE, LABEL]))


@pytest.fixture
async def editor_session(
    db: InfrahubDatabase,
    default_permission_backend: None,
    first_account: Node,
    session_first_account: AccountSession,
) -> AccountSession:
    await define_permissions(
        account=first_account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace="*",
                name="*",
                action=PermissionAction.ANY.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
        ],
    )
    return session_first_account


async def run_relationship_mutation(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    mutation: str,
    node_id: str,
    relationship_name: str,
    peer_ids: list[str],
) -> dict[str, Any]:
    captured = await run_mutation_and_capture(
        db=db,
        branch=branch,
        account_session=account_session,
        source=relationship_mutation(mutation=mutation),
        variables={"id": node_id, "name": relationship_name, "nodes": [{"id": peer_id} for peer_id in peer_ids]},
    )
    assert captured.errors is None
    assert captured.data
    payload = captured.data[mutation]
    assert response_entries(affected_nodes=payload["affected_nodes"]) == expected_entries_from_events(
        events=captured.events
    )
    return payload


def entries_by_id(affected_nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    entries = {node["id"]: node for node in affected_nodes}
    assert len(entries) == len(affected_nodes)
    return entries


def unlabelled_entry(node_id: str, kind: str) -> dict[str, Any]:
    return {"id": node_id, "kind": kind, "action": "UPDATED", "display_label": None, "hfid": None}


def labelled_entry(node_id: str, kind: str, name: str) -> dict[str, Any]:
    return {"id": node_id, "kind": kind, "action": "UPDATED", "display_label": name, "hfid": [name]}


async def test_relationship_add_of_peers_the_node_holds_reports_unchanged_and_an_empty_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
) -> None:
    tags = [await create_node(db=db, branch=default_branch, kind=LABEL_KIND, name=name) for name in ("blue", "red")]
    router = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1", tags=tags)

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation="RelationshipAdd",
        node_id=router.get_id(),
        relationship_name="tags",
        peer_ids=[tag.get_id() for tag in tags],
    )

    assert payload["action"] == "UNCHANGED"
    assert payload["affected_nodes"] == []


@dataclass
class GroupMembershipTestCase:
    name: str
    mutation: str
    on_user_branch: bool = False


GROUP_MEMBERSHIP_TEST_CASES: list[GroupMembershipTestCase] = [
    GroupMembershipTestCase(name="add", mutation="RelationshipAdd"),
    GroupMembershipTestCase(name="add_on_user_branch", mutation="RelationshipAdd", on_user_branch=True),
    GroupMembershipTestCase(name="remove", mutation="RelationshipRemove"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in GROUP_MEMBERSHIP_TEST_CASES])
async def test_members_change_lists_the_group_with_its_labels_and_each_member_without(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
    test_case: GroupMembershipTestCase,
) -> None:
    routers = [await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name=name) for name in ("r1", "r2")]
    members = routers if test_case.mutation == "RelationshipRemove" else []
    group = await create_node(
        db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="fleet", members=members
    )
    branch = await create_branch(db=db, branch_name="report-members") if test_case.on_user_branch else default_branch

    payload = await run_relationship_mutation(
        db=db,
        branch=branch,
        account_session=editor_session,
        mutation=test_case.mutation,
        node_id=group.get_id(),
        relationship_name="members",
        peer_ids=[router.get_id() for router in routers],
    )

    assert payload["action"] == "UPDATED"
    assert entries_by_id(affected_nodes=payload["affected_nodes"]) == {
        group.get_id(): labelled_entry(node_id=group.get_id(), kind=InfrahubKind.STANDARDGROUP, name="fleet"),
        routers[0].get_id(): unlabelled_entry(node_id=routers[0].get_id(), kind=ROUTER_KIND),
        routers[1].get_id(): unlabelled_entry(node_id=routers[1].get_id(), kind=ROUTER_KIND),
    }


@pytest.mark.parametrize("mutation", ["RelationshipAdd", "RelationshipRemove"])
async def test_member_of_groups_change_lists_the_node_with_its_labels_and_each_group_without(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
    mutation: str,
) -> None:
    groups = [
        await create_node(db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name=name)
        for name in ("edge", "core")
    ]
    member_of_groups = groups if mutation == "RelationshipRemove" else []
    router = await create_node(
        db=db, branch=default_branch, kind=ROUTER_KIND, name="r1", member_of_groups=member_of_groups
    )

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation=mutation,
        node_id=router.get_id(),
        relationship_name="member_of_groups",
        peer_ids=[group.get_id() for group in groups],
    )

    assert payload["action"] == "UPDATED"
    assert entries_by_id(affected_nodes=payload["affected_nodes"]) == {
        router.get_id(): labelled_entry(node_id=router.get_id(), kind=ROUTER_KIND, name="r1"),
        groups[0].get_id(): unlabelled_entry(node_id=groups[0].get_id(), kind=InfrahubKind.STANDARDGROUP),
        groups[1].get_id(): unlabelled_entry(node_id=groups[1].get_id(), kind=InfrahubKind.STANDARDGROUP),
    }


@pytest.mark.parametrize("mutation", ["RelationshipAdd", "RelationshipRemove"])
async def test_change_of_a_relationship_declared_back_lists_the_node_and_each_peer(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
    mutation: str,
) -> None:
    routers = [await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name=name) for name in ("r1", "r2")]
    site_routers = routers if mutation == "RelationshipRemove" else []
    site = await create_node(db=db, branch=default_branch, kind=SITE_KIND, name="Lakeside", routers=site_routers)

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation=mutation,
        node_id=site.get_id(),
        relationship_name="routers",
        peer_ids=[router.get_id() for router in routers],
    )

    assert payload["action"] == "UPDATED"
    assert response_entries(affected_nodes=payload["affected_nodes"]) == {
        (site.get_id(), "UPDATED"),
        (routers[0].get_id(), "UPDATED"),
        (routers[1].get_id(), "UPDATED"),
    }


async def test_relationship_add_of_an_attached_peer_and_a_new_peer_lists_the_node_and_the_new_peer(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
) -> None:
    attached = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1")
    new = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r2")
    site = await create_node(db=db, branch=default_branch, kind=SITE_KIND, name="Lakeside", routers=[attached])

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation="RelationshipAdd",
        node_id=site.get_id(),
        relationship_name="routers",
        peer_ids=[attached.get_id(), new.get_id()],
    )

    assert payload["action"] == "UPDATED"
    assert entries_by_id(affected_nodes=payload["affected_nodes"]) == {
        site.get_id(): labelled_entry(node_id=site.get_id(), kind=SITE_KIND, name="Lakeside"),
        new.get_id(): labelled_entry(node_id=new.get_id(), kind=ROUTER_KIND, name="r2"),
    }


async def test_relationship_add_of_profiles_the_node_holds_reports_unchanged(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
) -> None:
    profile = await create_node(
        db=db, branch=default_branch, kind=f"Profile{ROUTER_KIND}", profile_name="edge", profile_priority=10
    )
    router = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1", profiles=[profile])

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation="RelationshipAdd",
        node_id=router.get_id(),
        relationship_name="profiles",
        peer_ids=[profile.get_id()],
    )

    assert payload["action"] == "UNCHANGED"
    assert payload["affected_nodes"] == []


async def test_relationship_add_of_a_new_profile_lists_the_node_as_updated(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    editor_session: AccountSession,
) -> None:
    profile = await create_node(
        db=db,
        branch=default_branch,
        kind=f"Profile{ROUTER_KIND}",
        profile_name="edge",
        profile_priority=10,
        description="from the profile",
    )
    router = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1")

    payload = await run_relationship_mutation(
        db=db,
        branch=default_branch,
        account_session=editor_session,
        mutation="RelationshipAdd",
        node_id=router.get_id(),
        relationship_name="profiles",
        peer_ids=[profile.get_id()],
    )

    assert payload["action"] == "UPDATED"
    assert response_entries(affected_nodes=payload["affected_nodes"]) == {(router.get_id(), "UPDATED")}
