from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_TARGET_HOLDER,
    HolderKey,
    HolderVertex,
    OwnerOrigin,
    OwnerState,
    ResolvedOwnership,
)
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.database import InfrahubDatabase
from infrahub.graphql.error_formatter import format_graphql_errors
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.permissions.change_check.models import (
    ChangeSet,
    ItemChange,
    LinkChange,
    LinkEnd,
    MoveChange,
    OwnerChange,
)
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import WorkflowRecorder
from tests.component.graphql.resource_manager.number_pools.helpers import (
    CREATE_NUMBER_POOL,
    CREATE_NUMBER_POOL_WITH_BOUNDS,
    CREATE_RANGE,
    DELETE_NUMBER_POOL,
    DELETE_RANGE,
    UPDATE_POOL_RANGES,
)
from tests.constants import TestKind
from tests.helpers.graphql import graphql
from tests.helpers.ownership import add_node, live_owners, set_owners
from tests.helpers.schema import CASCADE_SCHEMA, DEVICE_SCHEMA, load_schema

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch

    from .conftest import RecordingChangeCheck

DEVICE = TestKind.DEVICE
INTERFACE = TestKind.PHYSICAL_INTERFACE
GROUP = InfrahubKind.STANDARDGROUP
CASCADE_NODE = "TestingCascadeNode"

UPDATE_NAME_AND_GROUPS = """
mutation($id: String!, $name: String!, $groups: [RelatedNodeInput]) {
    TestingDeviceUpdate(data: {id: $id, name: {value: $name}, member_of_groups: {peers: $groups}}) { ok }
}
"""

UPDATE_NAME_AND_MANUFACTURER = """
mutation($id: String!, $name: String!, $manufacturer: String!) {
    TestingDeviceUpdate(data: {id: $id, name: {value: $name}, manufacturer: {value: $manufacturer}}) { ok }
}
"""

RENAME_DEVICE = """
mutation($id: String!, $name: String!) {
    TestingDeviceUpdate(data: {id: $id, name: {value: $name}}) { ok }
}
"""

CLEAR_NAME_OWNER = """
mutation($id: String!) {
    TestingDeviceUpdate(data: {id: $id, name: {owner: null}}) { ok }
}
"""

SET_OWNERS = """
mutation($id: String!, $group_id: String!, $group_name: String!) {
    TestingDeviceUpdate(
        data: {
            id: $id
            name: {owner: $group_id}
            node_metadata: {owners: [{kind: "CoreAccountGroup", hfid: [$group_name]}]}
        }
    ) { ok }
}
"""

REPLACE_OWNERS = """
mutation($id: String!, $group_id: String!) {
    TestingDeviceUpdate(
        data: {
            id: $id
            manufacturer: {owners: [{id: $group_id}]}
            interfaces: {owners: [{id: $group_id}]}
            node_metadata: {owners: [{id: $group_id}]}
        }
    ) { ok }
}
"""

SET_NODE_OWNERS = """
mutation($id: String!, $group_id: String!) {
    TestingDeviceUpdate(data: {id: $id, node_metadata: {owners: [{id: $group_id}]}}) { ok }
}
"""

REPLACE_GIVEN_OWNERS = """
mutation($id: String!, $group_id: String!) {
    ProfileTestingDeviceUpdate(
        data: {
            id: $id
            node_metadata: {
                target_owners: [{id: $group_id}]
                target_field_owners: [{field: "manufacturer", owners: [{id: $group_id}]}]
            }
        }
    ) { ok }
}
"""

SET_NAME_SOURCES = """
mutation($id: String!, $group_id: String!) {
    TestingDeviceUpdate(data: {id: $id, name: {sources: [{id: $group_id}]}}) { ok }
}
"""

SET_INTERFACES_SOURCES = """
mutation($id: String!, $group_id: String!) {
    TestingDeviceUpdate(data: {id: $id, interfaces: {sources: [{id: $group_id}]}}) { ok }
}
"""

TWO_UPDATES = """
mutation($id: String!, $name: String!, $manufacturer: String!) {
    first: TestingDeviceUpdate(data: {id: $id, name: {value: $name}}) { ok }
    second: TestingDeviceUpdate(data: {id: $id, manufacturer: {value: $manufacturer}}) { ok }
}
"""

DELETE_DEVICE = """
mutation($id: String!) {
    TestingDeviceDelete(data: {id: $id}) { ok }
}
"""

DELETE_DEVICE_PROFILE = """
mutation($id: String!) {
    ProfileTestingDeviceDelete(data: {id: $id}) { ok }
}
"""

CREATE_DEVICE_FROM_TEMPLATE = """
mutation($name: String!, $template: String!, $profile: String!) {
    TestingDeviceCreate(
        data: {name: {value: $name}, object_template: {peer: {id: $template}}, profiles: {peers: [{id: $profile}]}}
    ) { ok object { id } }
}
"""

UPSERT_DEVICE = """
mutation($name: String!, $manufacturer: String!) {
    TestingDeviceUpsert(
        data: {
            name: {value: $name}, manufacturer: {value: $manufacturer}, weight: {value: 1}, airflow: {value: "Passive"}
        }
    ) { ok object { id } }
}
"""

SET_GROUP_MEMBERS = """
mutation($id: String!, $members: [RelatedNodeInput]) {
    CoreStandardGroupUpdate(data: {id: $id, members: {peers: $members}}) { ok }
}
"""

CREATE_GRAPHQL_QUERY = """
mutation($name: String!, $query: String!) {
    CoreGraphQLQueryCreate(data: {name: {value: $name}, query: {value: $query}}) { ok object { id } }
}
"""

UPDATE_GRAPHQL_QUERY = """
mutation($id: String!, $query: String!) {
    CoreGraphQLQueryUpdate(data: {id: $id, query: {value: $query}}) { ok }
}
"""

RELATIONSHIP_CHANGE = """
mutation($id: String!, $group: String!) {
    %(mutation)s(data: {id: $id, name: "member_of_groups", nodes: [{id: $group}]}) { ok }
}
"""

ADD_CHILD = """
mutation($id: String!, $name: String!, $child: String!) {
    RelationshipAdd(data: {id: $id, name: $name, nodes: [{id: $child}]}) { ok }
}
"""

UPDATE_CHILDREN = """
mutation($id: String!, $child: String!) {
    %(kind)sUpdate(data: {id: $id, %(field)s: {peers: [{id: $child}]}}) { ok }
}
"""

SET_GROUP_PARENT = """
mutation($id: String!, $parent: String!) {
    CoreStandardGroupUpdate(data: {id: $id, parent: {peer: {id: $parent}}}) { ok }
}
"""

RENAME_CASCADE_NODE = """
mutation($id: String!, $name: String!) {
    TestingCascadeNodeUpdate(data: {id: $id, name: {value: $name}}) { ok }
}
"""

UPDATE_COMPUTED_ATTRIBUTE = """
mutation($id: String!, $value: String!) {
    InfrahubUpdateComputedAttribute(data: {id: $id, kind: "TestingCascadeNode", attribute: "code", value: $value}) {
        ok
    }
}
"""

UPDATE_NUMBER_POOL = """
mutation($data: CoreNumberPoolUpdateInput!) {
    CoreNumberPoolUpdate(data: $data) { ok }
}
"""


@dataclass
class ParentSideAddCase:
    name: str
    parent_kind: str
    """A device holds its interfaces through a Parent relationship, and a group holds its children through a hierarchy."""

    children_field: str
    relationship_add: bool
    """True for `RelationshipAdd` on the parent, False for the update of the parent."""

    message: str
    """The error, with `{child_id}` for the ID of the child."""

    marks: tuple[pytest.MarkDecorator, ...] = ()


@dataclass
class PreviousOwnersReadCase:
    name: str
    change_check_fixture: str
    nb_owner_reads: int
    """The owner state reads of an update that sends the owners of the node."""


PREVIOUS_OWNERS_READ_CASES = [
    PreviousOwnersReadCase(
        name="check_that_needs_them", change_check_fixture="recording_change_check", nb_owner_reads=3
    ),
    PreviousOwnersReadCase(name="community_check", change_check_fixture="community_change_check", nb_owner_reads=2),
]


@dataclass
class DeletedProfileReadCase:
    name: str
    change_check_fixture: str
    deletes_profile: bool
    nb_relationship_reads: int
    """The reads of relationships by identifier of the delete, which also finds its cascade with one such read."""


DELETED_PROFILE_READ_CASES = [
    DeletedProfileReadCase(
        name="profile_and_check_that_asks",
        change_check_fixture="recording_change_check",
        deletes_profile=True,
        nb_relationship_reads=2,
    ),
    DeletedProfileReadCase(
        name="profile_and_community_check",
        change_check_fixture="community_change_check",
        deletes_profile=True,
        nb_relationship_reads=1,
    ),
    DeletedProfileReadCase(
        name="node_and_check_that_asks",
        change_check_fixture="recording_change_check",
        deletes_profile=False,
        nb_relationship_reads=1,
    ),
]


@dataclass
class TemplateCopyOwnerCase:
    name: str
    owner: str
    """The account group that the user gives to a node whose object template copied `network-emea` to it."""


TEMPLATE_COPY_OWNER_CASES = [
    TemplateCopyOwnerCase(name="other_owners", owner="network-apac"),
    TemplateCopyOwnerCase(name="same_owners", owner="network-emea"),
]


PARENT_SIDE_ADD_CASES = [
    ParentSideAddCase(
        name="relationship_add_to_the_interfaces_of_a_device",
        parent_kind=DEVICE,
        children_field="interfaces",
        relationship_add=True,
        message=f"'{{child_id}}' '{INTERFACE}' is already related to another peer on 'device'",
    ),
    ParentSideAddCase(
        name="update_of_the_interfaces_of_a_device",
        parent_kind=DEVICE,
        children_field="interfaces",
        relationship_add=False,
        message="Node {child_id} has 2 peers for interfaceholder__interfaces, maximum of 1 allowed",
    ),
    ParentSideAddCase(
        name="update_of_the_children_of_a_group",
        parent_kind=GROUP,
        children_field="children",
        relationship_add=False,
        message="Node {child_id} has 2 peers for parent__child, maximum of 1 allowed",
    ),
    ParentSideAddCase(
        name="relationship_add_to_the_children_of_a_group",
        parent_kind=GROUP,
        children_field="children",
        relationship_add=True,
        message=f"'{{child_id}}' '{GROUP}' is already related to another peer on 'parent'",
        marks=(
            pytest.mark.xfail(
                strict=True,
                reason=(
                    "RelationshipAdd checks the other side of a link only when the peer kind has one relationship"
                    " with the identifier, and a hierarchy has two (parent and children), so the child gets a"
                    " second parent"
                ),
            ),
        ),
    ),
]


@dataclass
class ChangeCheckDataset:
    branch: Branch
    session: AccountSession
    """The session of a member of `network-emea` who can change every kind."""

    groups: dict[str, str]
    """The ID of each account group, by name."""


async def _create_session(db: InfrahubDatabase, groups: dict[str, str]) -> AccountSession:
    """Create an account that can change every kind, as a member of `network-emea`."""
    permission = await add_node(
        db=db,
        kind=InfrahubKind.OBJECTPERMISSION,
        namespace="*",
        name="*",
        action=PermissionAction.ANY.value,
        decision=PermissionDecision.ALLOW_ALL.value,
    )
    role = await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name="editor", permissions=[permission])
    account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="emea-user", password="a-password")
    group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-emea", roles=[role], members=[account])
    groups["network-emea"] = group.id
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)


async def _device(db: InfrahubDatabase, name: str, nb_interfaces: int = 0) -> tuple[Node, list[Node]]:
    device = await add_node(db=db, kind=DEVICE, name=name, manufacturer="Acme", weight=1, airflow="Passive")
    interfaces = [
        await add_node(db=db, kind=INTERFACE, name=f"eth{index}", phys_type="SFP+ (10GE)", device=device)
        for index in range(nb_interfaces)
    ]
    return device, interfaces


async def _run(
    db: InfrahubDatabase,
    dataset: ChangeCheckDataset,
    source: str,
    variables: dict[str, Any],
    service: InfrahubServices | None = None,
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(
        db=db, branch=dataset.branch, account_session=dataset.session, service=service
    )
    return await graphql(
        schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
    )


def _formatted_errors(result: ExecutionResult) -> list[dict[str, Any]]:
    """Return the errors as the API gives them, without the position of each error in the request."""
    return [
        {key: value for key, value in error.items() if key != "locations"}
        for error in format_graphql_errors(list(result.errors or []))
    ]


def _refused_field(device: Node, field: str) -> dict[str, Any]:
    return {
        "message": f"Only the owners can update the field {field} of TestingDevice",
        "path": ["TestingDeviceUpdate"],
        "extensions": {
            "refusal": {
                "node_id": device.id,
                "kind": "TestingDevice",
                "node_label": f"label of {device.id}",
                "field": field,
                "side": None,
                "action": "update",
                "data": {"required_owner": "network-na"},
            },
            "code": "PERMISSION_DENIED",
            "http_status": 403,
            "data": {"action": "update", "resource_kind": "TestingDevice"},
        },
    }


async def _group_ids(db: InfrahubDatabase, branch: Branch, device: Node) -> set[str]:
    stored = await NodeManager.get_one(db=db, branch=branch, id=device.id, raise_on_error=True)
    return set(await stored.get_relationship("member_of_groups").get_peers(db=db))


async def _peer_ids(db: InfrahubDatabase, branch: Branch, node: Node, name: str) -> set[str]:
    stored = await NodeManager.get_one(db=db, branch=branch, id=node.id, raise_on_error=True)
    return set(await stored.get_relationship(name).get_peers(db=db))


async def _parents_and_child(db: InfrahubDatabase, kind: str, name: str) -> tuple[Node, Node, Node]:
    """Create two parents of a kind, and a child under the first one."""
    if kind == DEVICE:
        old_parent, interfaces = await _device(db=db, name=f"{name}-old", nb_interfaces=1)
        new_parent, _ = await _device(db=db, name=f"{name}-new")
        return old_parent, new_parent, interfaces[0]
    old_parent = await add_node(db=db, kind=kind, name=f"{name}-old")
    new_parent = await add_node(db=db, kind=kind, name=f"{name}-new")
    return old_parent, new_parent, await add_node(db=db, kind=kind, name=f"{name}-child", parent=old_parent)


async def _active_ids(db: InfrahubDatabase, branch: Branch, *nodes: Node) -> set[str]:
    return set(await NodeManager.get_many(db=db, branch=branch, ids=[node.id for node in nodes]))


@pytest.fixture(scope="class")
async def dataset(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
    default_permission_backend_scope_class: None,
) -> ChangeCheckDataset:
    branch = default_branch_scope_class
    await load_schema(db=db, schema=DEVICE_SCHEMA, branch_name=branch.name)
    await load_schema(db=db, schema=CASCADE_SCHEMA, branch_name=branch.name)
    groups = {
        name: (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)).id
        for name in ("network-na", "network-apac")
    }
    session = await _create_session(db=db, groups=groups)
    return ChangeCheckDataset(branch=branch, session=session, groups=groups)


class TestChangeCheckCalls:
    async def test_community_stores_each_kind_of_change_on_a_node_of_another_team(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset
    ) -> None:
        device, interfaces = await _device(db=db, name="community-device", nb_interfaces=1)
        await set_owners(db=db, branch=dataset.branch, node_id=device.id, owner_ids=(dataset.groups["network-na"],))
        group = await add_node(db=db, kind=GROUP, name="community-group")

        renamed = await _run(db, dataset, RENAME_DEVICE, {"id": device.id, "name": "community-device-renamed"})
        linked = await _run(
            db, dataset, RELATIONSHIP_CHANGE % {"mutation": "RelationshipAdd"}, {"id": device.id, "group": group.id}
        )
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=device.id, raise_on_error=True)
        group_ids = await _group_ids(db=db, branch=dataset.branch, device=device)
        deleted = await _run(db, dataset, DELETE_DEVICE, {"id": device.id})

        assert [renamed.errors, linked.errors, deleted.errors] == [None, None, None]
        assert stored.get_attribute("name").value == "community-device-renamed"
        assert group_ids == {group.id}
        assert await _active_ids(db, dataset.branch, device, *interfaces) == set()

    async def test_refused_field_writes_nothing_and_is_listed_with_its_reason(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="one-refused-field")
        group = await add_node(db=db, kind=GROUP, name="one-refused-field-group")
        recording_change_check.refused_fields = {"member_of_groups"}

        result = await _run(
            db,
            dataset,
            UPDATE_NAME_AND_GROUPS,
            {"id": device.id, "name": "one-refused-field-renamed", "groups": [{"id": group.id}]},
        )

        assert _formatted_errors(result) == [_refused_field(device=device, field="member_of_groups")]
        assert result.data == {"TestingDeviceUpdate": None}
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=device.id, raise_on_error=True)
        assert stored.get_attribute("name").value == "one-refused-field"
        assert await _group_ids(db=db, branch=dataset.branch, device=device) == set()
        assert [call.in_transaction for call in recording_change_check.calls] == [True]

    async def test_every_refused_field_is_listed_at_once(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="two-refused-fields")
        recording_change_check.refused_fields = {"name", "manufacturer"}

        result = await _run(
            db,
            dataset,
            UPDATE_NAME_AND_MANUFACTURER,
            {"id": device.id, "name": "two-refused-fields-renamed", "manufacturer": "Other"},
        )

        assert _formatted_errors(result) == [
            _refused_field(device=device, field="name"),
            _refused_field(device=device, field="manufacturer"),
        ]
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=device.id, raise_on_error=True)
        assert (stored.get_attribute("name").value, stored.get_attribute("manufacturer").value) == (
            "two-refused-fields",
            "Acme",
        )

    async def test_second_mutation_of_a_request_runs_when_the_first_is_refused(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="two-mutations")
        recording_change_check.refused_fields = {"name"}

        result = await _run(
            db, dataset, TWO_UPDATES, {"id": device.id, "name": "two-mutations-renamed", "manufacturer": "Other"}
        )

        assert result.data == {"first": None, "second": {"ok": True}}
        assert [(error["message"], error["path"]) for error in _formatted_errors(result)] == [
            ("Only the owners can update the field name of TestingDevice", ["first"])
        ]
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=device.id, raise_on_error=True)
        assert (stored.get_attribute("name").value, stored.get_attribute("manufacturer").value) == (
            "two-mutations",
            "Other",
        )

    async def test_change_from_the_peer_side_gives_both_ends_of_the_link(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="peer-side")
        group = await add_node(db=db, kind=GROUP, name="peer-side-group")

        result = await _run(db, dataset, SET_GROUP_MEMBERS, {"id": group.id, "members": [{"id": device.id}]})

        assert result.errors is None
        assert recording_change_check.change_sets == [
            ChangeSet(
                items=(ItemChange(node_id=group.id, kind=GROUP, action=PermissionAction.UPDATE, field="members"),),
                links=(
                    LinkChange(
                        identifier="group_member",
                        source=LinkEnd(node_id=group.id, kind=GROUP, field="members"),
                        peer=LinkEnd(node_id=device.id, kind=DEVICE, field="member_of_groups"),
                    ),
                ),
            )
        ]

    async def test_relationship_add_and_remove_give_both_ends_of_each_link(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="relationship-mutations")
        group = await add_node(db=db, kind=GROUP, name="relationship-mutations-group")
        variables = {"id": device.id, "group": group.id}

        added = await _run(db, dataset, RELATIONSHIP_CHANGE % {"mutation": "RelationshipAdd"}, variables)
        removed = await _run(db, dataset, RELATIONSHIP_CHANGE % {"mutation": "RelationshipRemove"}, variables)

        assert [added.errors, removed.errors] == [None, None]
        change_set = ChangeSet(
            items=(
                ItemChange(node_id=device.id, kind=DEVICE, action=PermissionAction.UPDATE, field="member_of_groups"),
            ),
            links=(
                LinkChange(
                    identifier="group_member",
                    source=LinkEnd(node_id=device.id, kind=DEVICE, field="member_of_groups"),
                    peer=LinkEnd(node_id=group.id, kind=GROUP, field="members"),
                ),
            ),
        )
        assert recording_change_check.change_sets == [change_set, change_set]
        assert [call.in_transaction for call in recording_change_check.calls] == [True, True]
        assert await _group_ids(db=db, branch=dataset.branch, device=device) == set()

    async def test_refused_relationship_add_and_remove_write_nothing(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="refused-relationship-mutations")
        groups = [await add_node(db=db, kind=GROUP, name=f"refused-relationship-group-{index}") for index in (1, 2)]
        await _run(
            db, dataset, RELATIONSHIP_CHANGE % {"mutation": "RelationshipAdd"}, {"id": device.id, "group": groups[0].id}
        )
        recording_change_check.refused_fields = {"member_of_groups"}

        added = await _run(
            db, dataset, RELATIONSHIP_CHANGE % {"mutation": "RelationshipAdd"}, {"id": device.id, "group": groups[1].id}
        )
        removed = await _run(
            db,
            dataset,
            RELATIONSHIP_CHANGE % {"mutation": "RelationshipRemove"},
            {"id": device.id, "group": groups[0].id},
        )

        message = "Only the owners can update the field member_of_groups of TestingDevice"
        assert [error["message"] for error in _formatted_errors(added)] == [message]
        assert [error["message"] for error in _formatted_errors(removed)] == [message]
        assert await _group_ids(db=db, branch=dataset.branch, device=device) == {groups[0].id}

    @pytest.mark.parametrize(
        "case", [pytest.param(case, id=case.name, marks=case.marks) for case in PARENT_SIDE_ADD_CASES]
    )
    async def test_node_that_has_a_parent_gets_no_second_parent_from_the_parent_side(
        self,
        db: InfrahubDatabase,
        dataset: ChangeCheckDataset,
        recording_change_check: RecordingChangeCheck,
        case: ParentSideAddCase,
    ) -> None:
        """A move from the parent side carries no old parent, so the write must refuse a child that already has one."""
        old_parent, new_parent, child = await _parents_and_child(db=db, kind=case.parent_kind, name=case.name)

        if case.relationship_add:
            result = await _run(
                db, dataset, ADD_CHILD, {"id": new_parent.id, "name": case.children_field, "child": child.id}
            )
        else:
            source = UPDATE_CHILDREN % {"kind": case.parent_kind, "field": case.children_field}
            result = await _run(db, dataset, source, {"id": new_parent.id, "child": child.id})

        assert [error["message"] for error in _formatted_errors(result)] == [case.message.format(child_id=child.id)]
        assert await _peer_ids(db, dataset.branch, old_parent, case.children_field) == {child.id}
        assert await _peer_ids(db, dataset.branch, new_parent, case.children_field) == set()
        assert recording_change_check.calls == []

    async def test_move_in_a_hierarchy_names_the_field_of_each_end_of_the_link(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The `parent` and the `children` of a hierarchy share one identifier."""
        old_parent, new_parent, child = await _parents_and_child(db=db, kind=GROUP, name="tree-move")
        orphan = await add_node(db=db, kind=GROUP, name="tree-move-orphan")

        moved = await _run(db, dataset, SET_GROUP_PARENT, {"id": child.id, "parent": new_parent.id})
        adopted = await _run(
            db,
            dataset,
            UPDATE_CHILDREN % {"kind": GROUP, "field": "children"},
            {"id": old_parent.id, "child": orphan.id},
        )

        assert [moved.errors, adopted.errors] == [None, None]
        assert await _peer_ids(db=db, branch=dataset.branch, node=child, name="parent") == {new_parent.id}
        assert await _peer_ids(db=db, branch=dataset.branch, node=orphan, name="parent") == {old_parent.id}
        identifier = "parent__child"
        child_end = LinkEnd(node_id=child.id, kind=GROUP, field="parent")
        assert recording_change_check.change_sets == [
            ChangeSet(
                items=(ItemChange(node_id=child.id, kind=GROUP, action=PermissionAction.UPDATE, field="parent"),),
                links=(
                    LinkChange(
                        identifier=identifier,
                        source=child_end,
                        peer=LinkEnd(node_id=old_parent.id, kind=GROUP, field="children"),
                    ),
                    LinkChange(
                        identifier=identifier,
                        source=child_end,
                        peer=LinkEnd(node_id=new_parent.id, kind=GROUP, field="children"),
                    ),
                ),
                moves=(
                    MoveChange(node_id=child.id, kind=GROUP, old_parent_id=old_parent.id, new_parent_id=new_parent.id),
                ),
            ),
            ChangeSet(
                items=(
                    ItemChange(node_id=old_parent.id, kind=GROUP, action=PermissionAction.UPDATE, field="children"),
                ),
                links=(
                    LinkChange(
                        identifier=identifier,
                        source=LinkEnd(node_id=old_parent.id, kind=GROUP, field="children"),
                        peer=LinkEnd(node_id=orphan.id, kind=GROUP, field="parent"),
                    ),
                ),
                moves=(MoveChange(node_id=orphan.id, kind=GROUP, old_parent_id=None, new_parent_id=old_parent.id),),
            ),
        ]

    async def test_delete_gives_every_node_of_the_cascade_before_the_delete(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, interfaces = await _device(db=db, name="cascade", nb_interfaces=2)
        all_ids = {device.id, *(interface.id for interface in interfaces)}

        result = await _run(db, dataset, DELETE_DEVICE, {"id": device.id})

        assert result.errors is None
        assert len(recording_change_check.calls) == 1
        call = recording_change_check.calls[0]
        assert set(call.change_set.items) == {
            ItemChange(node_id=device.id, kind=DEVICE, action=PermissionAction.DELETE),
            *(
                ItemChange(node_id=interface.id, kind=INTERFACE, action=PermissionAction.DELETE)
                for interface in interfaces
            ),
        }
        assert len(call.change_set.items) == 3
        assert set(call.change_set.cascade_node_ids) == {interface.id for interface in interfaces}
        assert (call.in_transaction, call.active_node_ids) == (True, all_ids)
        assert await _active_ids(db, dataset.branch, device, *interfaces) == set()

    async def test_refused_delete_deletes_no_node_of_the_cascade(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, interfaces = await _device(db=db, name="refused-cascade", nb_interfaces=2)
        recording_change_check.refused_node_actions = {PermissionAction.DELETE}

        result = await _run(db, dataset, DELETE_DEVICE, {"id": device.id})

        assert sorted(error["message"] for error in _formatted_errors(result)) == [
            "Only the owners can delete a node of TestingDevice",
            "Only the owners can delete a node of TestingPhysicalInterface",
            "Only the owners can delete a node of TestingPhysicalInterface",
        ]
        assert await _active_ids(db, dataset.branch, device, *interfaces) == {
            device.id,
            *(interface.id for interface in interfaces),
        }

    async def test_delete_of_a_profile_gives_each_node_that_loses_it(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """Two profiles have devices. The delete of one names its devices only."""
        deleted, kept = [
            await add_node(db=db, kind=f"Profile{DEVICE}", profile_name=f"deleted-profile-{name}", profile_priority=10)
            for name in ("deleted", "kept")
        ]
        devices = [
            await add_node(
                db=db,
                kind=DEVICE,
                name=f"deleted-profile-{index}",
                manufacturer="Acme",
                weight=1,
                airflow="Passive",
                profiles=[deleted, kept] if index else [deleted],
            )
            for index in range(2)
        ]
        other, _ = await _device(db=db, name="deleted-profile-other")
        await other.get_relationship("profiles").update(db=db, data=[kept])
        await other.save(db=db)

        result = await _run(
            db,
            dataset,
            DELETE_DEVICE_PROFILE,
            {"id": deleted.id},
            service=await InfrahubServices.new(workflow=WorkflowRecorder()),
        )

        assert result.errors is None
        assert len(recording_change_check.change_sets) == 1
        change_set = recording_change_check.change_sets[0]
        assert set(change_set.links) == {
            LinkChange(
                identifier="node__profile",
                source=LinkEnd(node_id=deleted.id, kind=f"Profile{DEVICE}", field="related_nodes"),
                peer=LinkEnd(node_id=device.id, kind=DEVICE, field="profiles"),
            )
            for device in devices
        }
        assert len(change_set.links) == 2
        assert change_set.items == (
            ItemChange(node_id=deleted.id, kind=f"Profile{DEVICE}", action=PermissionAction.DELETE),
        )
        assert [await _peer_ids(db, dataset.branch, device, "profiles") for device in devices] == [set(), {kept.id}]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DELETED_PROFILE_READ_CASES])
    async def test_delete_reads_the_nodes_of_a_profile_only_for_a_check_that_needs_them(
        self,
        db: InfrahubDatabase,
        dataset: ChangeCheckDataset,
        request: pytest.FixtureRequest,
        monkeypatch: pytest.MonkeyPatch,
        case: DeletedProfileReadCase,
    ) -> None:
        request.getfixturevalue(case.change_check_fixture)
        profile = await add_node(db=db, kind=f"Profile{DEVICE}", profile_name=f"read-{case.name}", profile_priority=10)
        device, _ = await _device(db=db, name=f"read-{case.name}")
        await device.get_relationship("profiles").update(db=db, data=[profile])
        await device.save(db=db)
        names: list[str] = []
        original = InfrahubDatabase.execute_query_with_metadata

        async def record(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> Any:
            names.append(kwargs.get("name") or (args[2] if len(args) > 2 else "undefined"))
            return await original(self, *args, **kwargs)

        monkeypatch.setattr(InfrahubDatabase, "execute_query_with_metadata", record)

        result = await _run(
            db,
            dataset,
            DELETE_DEVICE_PROFILE if case.deletes_profile else DELETE_DEVICE,
            {"id": profile.id if case.deletes_profile else device.id},
            service=await InfrahubServices.new(workflow=WorkflowRecorder()),
        )

        assert result.errors is None
        assert names.count("relationship_get_identifier") == case.nb_relationship_reads

    async def test_create_gives_the_node_with_the_owners_that_apply_before_the_commit(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The profile and the object template both give owners, and the owners of the profile apply."""
        template, profile = await self._template_and_profile(db=db, dataset=dataset, name="create")
        variables = {"name": "created-device", "template": template.id, "profile": profile.id}

        result = await _run(db, dataset, CREATE_DEVICE_FROM_TEMPLATE, variables)

        assert result.errors is None
        assert result.data
        device_id = result.data["TestingDeviceCreate"]["object"]["id"]
        assert len(recording_change_check.calls) == 1
        call = recording_change_check.calls[0]
        assert {(item.node_id, item.kind, item.action, item.field) for item in call.change_set.items} == {
            (device_id, DEVICE, PermissionAction.CREATE, field)
            for field in (None, "name", "object_template", "profiles")
        }
        assert call.change_set.created_node_ids == (device_id,)
        assert call.change_set.owner_changes == ()
        assert (call.in_transaction, call.active_node_ids) == (True, {device_id})
        assert call.owner_ids == {device_id: (dataset.groups["network-na"],)}
        interfaces = await NodeManager.query(
            db=db, branch=dataset.branch, schema=INTERFACE, filters={"device__ids": [device_id]}
        )
        assert [interface.get_attribute("name").value for interface in interfaces] == ["eth0"]

    async def test_refused_create_writes_no_node(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        template, profile = await self._template_and_profile(db=db, dataset=dataset, name="refused-create")
        recording_change_check.refused_node_actions = {PermissionAction.CREATE}
        variables = {"name": "refused-device", "template": template.id, "profile": profile.id}
        nb_interfaces = await NodeManager.count(db=db, branch=dataset.branch, schema=INTERFACE)

        result = await _run(db, dataset, CREATE_DEVICE_FROM_TEMPLATE, variables)

        assert [error["message"] for error in _formatted_errors(result)] == [
            "Only the owners can create a node of TestingDevice"
        ]
        devices = await NodeManager.query(
            db=db, branch=dataset.branch, schema=DEVICE, filters={"name__value": "refused-device"}
        )
        assert devices == []
        assert await NodeManager.count(db=db, branch=dataset.branch, schema=INTERFACE) == nb_interfaces

    async def test_rename_gives_the_renamed_node_only(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="rename", nb_interfaces=1)

        result = await _run(db, dataset, RENAME_DEVICE, {"id": device.id, "name": "rename-done"})

        assert result.errors is None
        assert recording_change_check.change_sets == [
            ChangeSet(items=(ItemChange(node_id=device.id, kind=DEVICE, action=PermissionAction.UPDATE, field="name"),))
        ]

    async def test_values_computed_from_a_rename_are_not_checked(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The rename recomputes a computed attribute, the display label and the human-friendly ID of the node."""
        node = await add_node(db=db, kind=CASCADE_NODE, name="computed")

        renamed = await _run(db, dataset, RENAME_CASCADE_NODE, {"id": node.id, "name": "computed-renamed"})

        assert renamed.errors is None
        assert recording_change_check.change_sets == [
            ChangeSet(
                items=(ItemChange(node_id=node.id, kind=CASCADE_NODE, action=PermissionAction.UPDATE, field="name"),)
            )
        ]

    async def test_update_of_a_computed_attribute_is_checked_as_an_update_of_the_attribute(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        node = await add_node(db=db, kind=CASCADE_NODE, name="computed-update")
        # The update of a computed attribute sends its event itself.
        service = await InfrahubServices.new(event=MemoryInfrahubEvent())

        updated = await _run(
            db, dataset, UPDATE_COMPUTED_ATTRIBUTE, {"id": node.id, "value": "updated"}, service=service
        )
        recording_change_check.refused_fields.add("code")
        refused = await _run(
            db, dataset, UPDATE_COMPUTED_ATTRIBUTE, {"id": node.id, "value": "refused"}, service=service
        )

        assert updated.errors is None
        assert [error["message"] for error in _formatted_errors(refused)] == [
            f"Only the owners can update the field code of {CASCADE_NODE}"
        ]
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=node.id, raise_on_error=True)
        assert stored.get_attribute("code").value == "updated"
        code_update = ChangeSet(
            items=(ItemChange(node_id=node.id, kind=CASCADE_NODE, action=PermissionAction.UPDATE, field="code"),)
        )
        assert recording_change_check.change_sets == [code_update, code_update]

    async def test_values_that_the_mutation_derives_from_the_input_are_not_checked(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The analysis of the query of a GraphQL query sets its models, depth, height, operations and variables."""
        query_kind = InfrahubKind.GRAPHQLQUERY
        created = await _run(
            db, dataset, CREATE_GRAPHQL_QUERY, {"name": "devices", "query": "query { TestingDevice { count } }"}
        )
        assert created.errors is None
        assert created.data
        query_id = created.data["CoreGraphQLQueryCreate"]["object"]["id"]
        updated = await _run(
            db,
            dataset,
            UPDATE_GRAPHQL_QUERY,
            {"id": query_id, "query": "query($name: String) { TestingDevice(name__value: $name) { count } }"},
        )

        assert updated.errors is None
        stored = await NodeManager.get_one(db=db, branch=dataset.branch, id=query_id, raise_on_error=True)
        assert stored.get_attribute("variables").value == [
            {"name": "name", "type": "String", "required": False, "default_value": None}
        ]
        create_set, update_set = recording_change_check.change_sets
        assert set(create_set.items) == {
            ItemChange(node_id=query_id, kind=query_kind, action=PermissionAction.CREATE),
            ItemChange(node_id=query_id, kind=query_kind, action=PermissionAction.CREATE, field="name"),
            ItemChange(node_id=query_id, kind=query_kind, action=PermissionAction.CREATE, field="query"),
        }
        assert len(create_set.items) == 3
        assert (create_set.links, create_set.created_node_ids) == ((), (query_id,))
        assert update_set == ChangeSet(
            items=(ItemChange(node_id=query_id, kind=query_kind, action=PermissionAction.UPDATE, field="query"),)
        )

    async def test_owners_that_the_user_sends_give_owner_changes(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The deprecated `owner` of an attribute counts as owners that the user sends."""
        device, _ = await _device(db=db, name="owner-input")
        group_id = dataset.groups["network-na"]

        result = await _run(
            db, dataset, SET_OWNERS, {"id": device.id, "group_id": group_id, "group_name": "network-na"}
        )

        assert result.errors is None
        [change_set] = recording_change_check.change_sets
        assert (change_set.items, change_set.links, change_set.moves) == ((), (), ())
        no_owner = ResolvedOwnership(state=OwnerState.INHERIT, owners=(), origin=None, origin_node_id=None)
        assert set(change_set.owner_changes) == {
            OwnerChange(node_id=device.id, kind=DEVICE, previous_ownership=no_owner),
            OwnerChange(node_id=device.id, kind=DEVICE, field="name", previous_ownership=no_owner),
        }

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PREVIOUS_OWNERS_READ_CASES])
    async def test_update_reads_the_previous_owners_only_for_a_check_that_needs_them(
        self,
        db: InfrahubDatabase,
        dataset: ChangeCheckDataset,
        request: pytest.FixtureRequest,
        monkeypatch: pytest.MonkeyPatch,
        case: PreviousOwnersReadCase,
    ) -> None:
        request.getfixturevalue(case.change_check_fixture)
        device, _ = await _device(db=db, name=f"previous-read-{case.name}")
        names: list[str] = []
        original = InfrahubDatabase.execute_query_with_metadata

        async def record(self: InfrahubDatabase, *args: Any, **kwargs: Any) -> Any:
            names.append(kwargs.get("name") or (args[2] if len(args) > 2 else "undefined"))
            return await original(self, *args, **kwargs)

        monkeypatch.setattr(InfrahubDatabase, "execute_query_with_metadata", record)

        result = await _run(db, dataset, SET_NODE_OWNERS, {"id": device.id, "group_id": dataset.groups["network-na"]})

        assert result.errors is None
        assert names.count("ownership_node_owner_state_read") == case.nb_owner_reads

    async def test_owner_change_gives_the_owners_that_applied_before_the_write(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """A device stores owners on the node, on an attribute and on a relationship, and a profile on what it gives."""
        device, _ = await _device(db=db, name="previous-owners")
        profile = await add_node(
            db=db, kind=f"Profile{DEVICE}", profile_name="previous-owners-profile", profile_priority=10
        )
        previous = (dataset.groups["network-na"],)
        for node, holder in (
            (device, NODE_HOLDER),
            (device, HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="manufacturer")),
            (
                device,
                HolderKey(
                    vertex=HolderVertex.FIELD_SET, identifier="interfaceholder__interfaces", direction="bidirectional"
                ),
            ),
            (profile, NODE_TARGET_HOLDER),
            (profile, HolderKey(vertex=HolderVertex.TARGET_SET, attribute="manufacturer")),
        ):
            await set_owners(db=db, branch=dataset.branch, node_id=node.id, owner_ids=previous, holder=holder)
        group_id = dataset.groups["network-emea"]

        results = [
            await _run(db, dataset, REPLACE_OWNERS, {"id": device.id, "group_id": group_id}),
            await _run(
                db,
                dataset,
                REPLACE_GIVEN_OWNERS,
                {"id": profile.id, "group_id": group_id},
                service=await InfrahubServices.new(workflow=WorkflowRecorder()),
            ),
        ]

        assert [result.errors for result in results] == [None, None]
        own = ResolvedOwnership(
            state=OwnerState.OWNERS,
            owners=live_owners(*previous),
            origin=OwnerOrigin.SELF,
            origin_node_id=device.id,
        )
        given = ResolvedOwnership(
            state=OwnerState.OWNERS,
            owners=live_owners(*previous),
            origin=OwnerOrigin.SELF,
            origin_node_id=profile.id,
        )
        assert [set(change_set.owner_changes) for change_set in recording_change_check.change_sets] == [
            {
                OwnerChange(node_id=device.id, kind=DEVICE, previous_ownership=own),
                OwnerChange(node_id=device.id, kind=DEVICE, field="manufacturer", previous_ownership=own),
                OwnerChange(node_id=device.id, kind=DEVICE, field="interfaces", previous_ownership=own),
            },
            {
                OwnerChange(
                    node_id=profile.id,
                    kind=f"Profile{DEVICE}",
                    field="node_metadata__target_owners",
                    previous_ownership=given,
                ),
                OwnerChange(
                    node_id=profile.id,
                    kind=f"Profile{DEVICE}",
                    field="manufacturer__target_owners",
                    previous_ownership=given,
                ),
            },
        ]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in TEMPLATE_COPY_OWNER_CASES])
    async def test_owner_change_of_a_node_with_a_template_copy_gives_the_owners_of_its_profile(
        self,
        db: InfrahubDatabase,
        dataset: ChangeCheckDataset,
        recording_change_check: RecordingChangeCheck,
        case: TemplateCopyOwnerCase,
    ) -> None:
        """The object template copies `network-emea` to the device, and its profile gives `network-na`, which applies."""
        template, profile = await self._template_and_profile(db=db, dataset=dataset, name=f"copy-{case.name}")
        created = await _run(
            db,
            dataset,
            CREATE_DEVICE_FROM_TEMPLATE,
            {"name": f"copy-{case.name}", "template": template.id, "profile": profile.id},
        )
        assert created.errors is None
        assert created.data
        device_id = created.data["TestingDeviceCreate"]["object"]["id"]
        recording_change_check.calls.clear()

        updated = await _run(db, dataset, SET_NODE_OWNERS, {"id": device_id, "group_id": dataset.groups[case.owner]})

        assert updated.errors is None
        from_profile = ResolvedOwnership(
            state=OwnerState.INHERIT,
            owners=live_owners(dataset.groups["network-na"]),
            origin=OwnerOrigin.PROFILE,
            origin_node_id=profile.id,
        )
        assert recording_change_check.change_sets == [
            ChangeSet(owner_changes=(OwnerChange(node_id=device_id, kind=DEVICE, previous_ownership=from_profile),))
        ]

    async def test_null_in_the_owner_input_of_an_attribute_gives_no_owner_change(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="owner-null")
        await set_owners(
            db=db,
            branch=dataset.branch,
            node_id=device.id,
            owner_ids=(dataset.groups["network-na"],),
            holder=HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="name"),
        )

        result = await _run(db, dataset, CLEAR_NAME_OWNER, {"id": device.id})

        assert result.errors is None
        assert recording_change_check.change_sets == []

    async def test_sources_of_an_attribute_give_an_update_of_the_attribute(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="name-sources")

        result = await _run(db, dataset, SET_NAME_SOURCES, {"id": device.id, "group_id": dataset.groups["network-na"]})

        assert result.errors is None
        assert recording_change_check.change_sets == [
            ChangeSet(items=(ItemChange(node_id=device.id, kind=DEVICE, action=PermissionAction.UPDATE, field="name"),))
        ]

    async def test_sources_of_a_relationship_give_an_update_of_the_relationship(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="interfaces-sources")

        result = await _run(
            db, dataset, SET_INTERFACES_SOURCES, {"id": device.id, "group_id": dataset.groups["network-na"]}
        )

        assert result.errors is None
        assert recording_change_check.change_sets == [
            ChangeSet(
                items=(ItemChange(node_id=device.id, kind=DEVICE, action=PermissionAction.UPDATE, field="interfaces"),)
            )
        ]

    async def test_upsert_calls_the_check_at_the_create_and_at_the_update(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """The update sends the stored name again, so only the manufacturer is in its change set."""
        created = await _run(db, dataset, UPSERT_DEVICE, {"name": "upsert", "manufacturer": "Acme"})
        updated = await _run(db, dataset, UPSERT_DEVICE, {"name": "upsert", "manufacturer": "Other"})

        assert [created.errors, updated.errors] == [None, None]
        assert created.data
        device_id = created.data["TestingDeviceUpsert"]["object"]["id"]
        create_set, update_set = recording_change_check.change_sets
        assert create_set.created_node_ids == (device_id,)
        assert create_set.items[0] == ItemChange(node_id=device_id, kind=DEVICE, action=PermissionAction.CREATE)
        assert update_set == ChangeSet(
            items=(ItemChange(node_id=device_id, kind=DEVICE, action=PermissionAction.UPDATE, field="manufacturer"),)
        )

    async def test_number_pool_and_range_deletes_give_their_nodes_before_the_delete(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        pool_kind, range_kind = InfrahubKind.NUMBERPOOL, InfrahubKind.NUMBERPOOLRANGE
        created = await _run(
            db,
            dataset,
            CREATE_NUMBER_POOL,
            {"name": "heights", "node": DEVICE, "node_attribute": "height", "start_range": 1, "end_range": 10},
        )
        assert created.errors is None
        assert created.data
        pool_id = created.data["CoreNumberPoolCreate"]["object"]["id"]
        added = await _run(db, dataset, CREATE_RANGE, {"pool_id": pool_id, "start": 20, "end": 30, "weight": 2000})
        assert added.errors is None
        assert added.data
        second_range_id = added.data["CoreNumberPoolRangeCreate"]["object"]["id"]
        first_range_id = next(
            pool_range.get_id()
            for pool_range in await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
            if pool_range.get_id() != second_range_id
        )
        recording_change_check.calls.clear()

        range_deleted = await _run(db, dataset, DELETE_RANGE, {"range_id": second_range_id})
        pool_deleted = await _run(db, dataset, DELETE_NUMBER_POOL, {"id": pool_id})

        assert [range_deleted.errors, pool_deleted.errors] == [None, None]
        range_call, pool_call = recording_change_check.calls
        assert range_call.change_set == ChangeSet(
            items=(ItemChange(node_id=second_range_id, kind=range_kind, action=PermissionAction.DELETE),)
        )
        assert (range_call.in_transaction, range_call.active_node_ids) == (True, {second_range_id})
        assert set(pool_call.change_set.items) == {
            ItemChange(node_id=pool_id, kind=pool_kind, action=PermissionAction.DELETE),
            ItemChange(node_id=first_range_id, kind=range_kind, action=PermissionAction.DELETE),
        }
        assert pool_call.change_set.cascade_node_ids == (first_range_id,)
        assert (pool_call.in_transaction, pool_call.active_node_ids) == (True, {pool_id, first_range_id})

    async def test_number_pool_create_and_update_give_the_ranges_that_they_write(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        """A deleted range is in a call before the delete, the created and updated ranges in a call after the writes.

        The bounds that the pool create copies from its ranges are not in the set of the pool.
        """
        pool_kind, range_kind = InfrahubKind.NUMBERPOOL, InfrahubKind.NUMBERPOOLRANGE
        pool_data = {
            "name": {"value": "pool-with-ranges"},
            "node": {"value": DEVICE},
            "node_attribute": {"value": "height"},
            "ranges": {
                "peers": [
                    {"start": 100, "end": 110, "allocation_weight": 1000},
                    {"start": 120, "end": 130, "allocation_weight": 1000},
                ]
            },
        }
        created = await _run(db, dataset, CREATE_NUMBER_POOL_WITH_BOUNDS, {"data": pool_data})
        assert created.errors is None
        assert created.data
        pool_id = created.data["CoreNumberPoolCreate"]["object"]["id"]
        repository = NumberPoolRepository(db=db)
        first_id, second_id = [pool_range.get_id() for pool_range in await repository.get_ranges(pool_id=pool_id)]
        create_calls = list(recording_change_check.calls)
        recording_change_check.calls.clear()

        updated = await _run(
            db,
            dataset,
            UPDATE_POOL_RANGES,
            {
                "pool_id": pool_id,
                "ranges": [
                    {"start": 100, "end": 110, "allocation_weight": 2000},
                    {"start": 140, "end": 150, "allocation_weight": 1000},
                ],
            },
        )

        assert updated.errors is None
        kept_id, new_id = [pool_range.get_id() for pool_range in await repository.get_ranges(pool_id=pool_id)]
        assert kept_id == first_id

        def range_create(range_id: str) -> set[ItemChange]:
            return {ItemChange(node_id=range_id, kind=range_kind, action=PermissionAction.CREATE)} | {
                ItemChange(node_id=range_id, kind=range_kind, action=PermissionAction.CREATE, field=name)
                for name in ("start", "end", "allocation_weight", "pool")
            }

        def range_link(range_id: str) -> LinkChange:
            return LinkChange(
                identifier="numberpool__range",
                source=LinkEnd(node_id=range_id, kind=range_kind, field="pool"),
                peer=LinkEnd(node_id=pool_id, kind=pool_kind, field="ranges"),
            )

        pool_create, ranges_create = [call.change_set for call in create_calls]
        assert set(pool_create.items) == {
            ItemChange(node_id=pool_id, kind=pool_kind, action=PermissionAction.CREATE)
        } | {
            ItemChange(node_id=pool_id, kind=pool_kind, action=PermissionAction.CREATE, field=name)
            for name in ("name", "node", "node_attribute")
        }
        assert len(pool_create.items) == 4
        assert set(ranges_create.items) == range_create(range_id=first_id) | range_create(range_id=second_id)
        assert len(ranges_create.items) == 10
        assert ranges_create.links == (range_link(range_id=first_id), range_link(range_id=second_id))
        assert ranges_create.created_node_ids == (first_id, second_id)
        delete_call, writes_call = recording_change_check.calls
        assert delete_call.change_set == ChangeSet(
            items=(ItemChange(node_id=second_id, kind=range_kind, action=PermissionAction.DELETE),)
        )
        assert (delete_call.in_transaction, delete_call.active_node_ids) == (True, {second_id})
        assert set(writes_call.change_set.items) == range_create(range_id=new_id) | {
            ItemChange(node_id=kept_id, kind=range_kind, action=PermissionAction.UPDATE, field="allocation_weight")
        }
        assert len(writes_call.change_set.items) == 6
        assert writes_call.change_set.links == (range_link(range_id=new_id),)
        assert writes_call.change_set.created_node_ids == (new_id,)
        assert writes_call.in_transaction

    async def test_refused_range_delete_writes_nothing(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        pool_data = {
            "name": {"value": "pool-with-refused-delete"},
            "node": {"value": DEVICE},
            "node_attribute": {"value": "height"},
            "ranges": {
                "peers": [
                    {"start": 300, "end": 310, "allocation_weight": 1000},
                    {"start": 320, "end": 330, "allocation_weight": 1000},
                ]
            },
        }
        created = await _run(db, dataset, CREATE_NUMBER_POOL_WITH_BOUNDS, {"data": pool_data})
        assert created.errors is None
        assert created.data
        pool_id = created.data["CoreNumberPoolCreate"]["object"]["id"]
        repository = NumberPoolRepository(db=db)
        first_id, second_id = [pool_range.get_id() for pool_range in await repository.get_ranges(pool_id=pool_id)]
        recording_change_check.refused_node_actions = {PermissionAction.DELETE}

        result = await _run(
            db,
            dataset,
            UPDATE_NUMBER_POOL,
            {
                "data": {
                    "id": pool_id,
                    "name": {"value": "pool-with-refused-delete-renamed"},
                    "ranges": {"peers": [{"start": 300, "end": 310, "allocation_weight": 2000}]},
                }
            },
        )

        assert [error["message"] for error in _formatted_errors(result)] == [
            "Only the owners can delete a node of CoreNumberPoolRange"
        ]
        pool = await NodeManager.get_one(db=db, id=pool_id, branch=dataset.branch, raise_on_error=True)
        assert pool.get_attribute("name").value == "pool-with-refused-delete"
        assert [
            (pool_range.get_id(), pool_range.start.value, pool_range.end.value, pool_range.allocation_weight.value)
            for pool_range in await repository.get_ranges(pool_id=pool_id)
        ] == [(first_id, 300, 310, 1000), (second_id, 320, 330, 1000)]

    async def test_request_without_an_account_session_is_not_checked(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, recording_change_check: RecordingChangeCheck
    ) -> None:
        device, _ = await _device(db=db, name="no-session")
        recording_change_check.refused_fields = {"name"}
        gql_params = await prepare_graphql_params(db=db, branch=dataset.branch)

        result = await graphql(
            schema=gql_params.schema,
            source=RENAME_DEVICE,
            context_value=gql_params.context,
            variable_values={"id": device.id, "name": "no-session-renamed"},
        )

        assert result.errors is None
        assert recording_change_check.calls == []

    async def _template_and_profile(
        self, db: InfrahubDatabase, dataset: ChangeCheckDataset, name: str
    ) -> tuple[Node, Node]:
        """Create a device template with one interface that gives `network-emea`, and a profile that gives `network-na`."""
        template = await add_node(
            db=db,
            kind=f"Template{DEVICE}",
            template_name=f"{name}-template",
            manufacturer="Acme",
            weight=1,
            airflow="Passive",
        )
        await add_node(
            db=db,
            kind=f"Template{INTERFACE}",
            template_name=f"{name}-template-eth0",
            name="eth0",
            phys_type="SFP+ (10GE)",
            device=template.id,
        )
        profile = await add_node(db=db, kind=f"Profile{DEVICE}", profile_name=f"{name}-profile", profile_priority=10)
        for node, group in ((template, "network-emea"), (profile, "network-na")):
            await set_owners(
                db=db,
                branch=dataset.branch,
                node_id=node.id,
                owner_ids=(dataset.groups[group],),
                holder=NODE_TARGET_HOLDER,
            )
        return template, profile


CREATE_PREFIX = """
mutation($prefix: String!) {
    IpamIPPrefixCreate(data: {prefix: {value: $prefix}}) { ok object { id } }
}
"""

CREATE_ADDRESS = """
mutation($address: String!) {
    IpamIPAddressCreate(data: {address: {value: $address}}) { ok object { id } }
}
"""

UPDATE_ADDRESS = """
mutation($id: String!, $description: String!) {
    IpamIPAddressUpdate(data: {id: $id, description: {value: $description}}) { ok }
}
"""

DELETE_PREFIX = """
mutation($id: String!) {
    IpamIPPrefixDelete(data: {id: $id}) { ok }
}
"""

CONVERT_PERSON = """
mutation($id: String!) {
    ConvertObjectType(
        data: {
            node_id: $id
            target_kind: "TestconvPerson2"
            fields_mapping: {name: {source_field: "name"}, age: {data: {attribute_value: 30}}}
        }
    ) { ok node }
}
"""


async def test_ipam_mutations_call_the_check(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_permission_backend: None,
    recording_change_check: RecordingChangeCheck,
) -> None:
    default_branch.update_schema_hash()
    dataset = ChangeCheckDataset(branch=default_branch, session=await _create_session(db=db, groups={}), groups={})

    prefix = await _run(db, dataset, CREATE_PREFIX, {"prefix": "10.0.0.0/24"})
    address = await _run(db, dataset, CREATE_ADDRESS, {"address": "10.0.0.1/24"})
    assert [prefix.errors, address.errors] == [None, None]
    assert prefix.data
    assert address.data
    prefix_id = prefix.data["IpamIPPrefixCreate"]["object"]["id"]
    address_id = address.data["IpamIPAddressCreate"]["object"]["id"]
    updated = await _run(db, dataset, UPDATE_ADDRESS, {"id": address_id, "description": "gateway"})
    recording_change_check.refused_node_actions = {PermissionAction.DELETE}
    refused = await _run(db, dataset, DELETE_PREFIX, {"id": prefix_id})
    still_active = set(await NodeManager.get_many(db=db, branch=default_branch, ids=[prefix_id, address_id]))
    recording_change_check.refused_node_actions = set()
    deleted = await _run(db, dataset, DELETE_PREFIX, {"id": prefix_id})

    assert [updated.errors, deleted.errors] == [None, None]
    assert [error["message"] for error in _formatted_errors(refused)] == [
        "Only the owners can delete a node of IpamIPPrefix"
    ]
    assert still_active == {prefix_id, address_id}
    create_prefix, create_address, update_address, refused_delete, delete_prefix = recording_change_check.calls
    # The default namespace that the create sets is not in the set, because the user did not send it.
    assert create_prefix.change_set == ChangeSet(
        items=(
            ItemChange(node_id=prefix_id, kind="IpamIPPrefix", action=PermissionAction.CREATE),
            ItemChange(node_id=prefix_id, kind="IpamIPPrefix", action=PermissionAction.CREATE, field="prefix"),
        ),
        created_node_ids=(prefix_id,),
    )
    assert create_address.change_set == ChangeSet(
        items=(
            ItemChange(node_id=address_id, kind="IpamIPAddress", action=PermissionAction.CREATE),
            ItemChange(node_id=address_id, kind="IpamIPAddress", action=PermissionAction.CREATE, field="address"),
        ),
        created_node_ids=(address_id,),
    )
    assert update_address.change_set == ChangeSet(
        items=(
            ItemChange(node_id=address_id, kind="IpamIPAddress", action=PermissionAction.UPDATE, field="description"),
        )
    )
    delete_set = ChangeSet(items=(ItemChange(node_id=prefix_id, kind="IpamIPPrefix", action=PermissionAction.DELETE),))
    assert [refused_delete.change_set, delete_prefix.change_set] == [delete_set, delete_set]
    assert [call.in_transaction for call in recording_change_check.calls] == [True] * 5
    assert delete_prefix.active_node_ids == {prefix_id}
    assert set(await NodeManager.get_many(db=db, branch=default_branch, ids=[prefix_id, address_id])) == {address_id}


IP_UPSERT_CASES = [("IpamIPPrefix", "prefix", "10.0.0.0/24"), ("IpamIPAddress", "address", "10.0.0.1/24")]


def _upsert_ip(kind: str) -> str:
    return f"mutation($data: {kind}UpsertInput!) {{ {kind}Upsert(data: $data) {{ ok object {{ id }} }} }}"


@pytest.mark.parametrize(("kind", "value_name", "value"), IP_UPSERT_CASES)
async def test_ip_upsert_that_creates_does_not_check_the_default_namespace(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_permission_backend: None,
    recording_change_check: RecordingChangeCheck,
    kind: str,
    value_name: str,
    value: str,
) -> None:
    default_branch.update_schema_hash()
    dataset = ChangeCheckDataset(branch=default_branch, session=await _create_session(db=db, groups={}), groups={})

    result = await _run(db, dataset, _upsert_ip(kind), {"data": {value_name: {"value": value}}})

    assert result.errors is None
    assert result.data
    node_id = result.data[f"{kind}Upsert"]["object"]["id"]
    stored = await NodeManager.get_one(db=db, branch=default_branch, id=node_id, raise_on_error=True)
    assert (await stored.get_relationship("ip_namespace").get_peer(db=db)).id == default_ipnamespace.id
    assert [call.change_set for call in recording_change_check.calls] == [
        ChangeSet(
            items=(
                ItemChange(node_id=node_id, kind=kind, action=PermissionAction.CREATE),
                ItemChange(node_id=node_id, kind=kind, action=PermissionAction.CREATE, field=value_name),
            ),
            created_node_ids=(node_id,),
        )
    ]


@pytest.mark.parametrize(
    "namespace_input", [{}, {"ip_namespace": {"peer": None}}], ids=["namespace_left_out", "namespace_null"]
)
@pytest.mark.parametrize(("kind", "value_name", "value"), IP_UPSERT_CASES)
async def test_ip_upsert_that_updates_keeps_the_namespace_of_the_node(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    default_permission_backend: None,
    recording_change_check: RecordingChangeCheck,
    kind: str,
    value_name: str,
    value: str,
    namespace_input: dict[str, dict[str, None]],
) -> None:
    default_branch.update_schema_hash()
    dataset = ChangeCheckDataset(branch=default_branch, session=await _create_session(db=db, groups={}), groups={})
    namespace = await add_node(db=db, kind=InfrahubKind.NAMESPACE, name="other")
    node = await add_node(db=db, kind=kind, ip_namespace=namespace, **{value_name: value})

    result = await _run(
        db,
        dataset,
        _upsert_ip(kind),
        {"data": {"id": node.id, "description": {"value": "upserted"}, **namespace_input}},
    )

    assert result.errors is None
    stored = await NodeManager.get_one(db=db, branch=default_branch, id=node.id, raise_on_error=True)
    assert (await stored.get_relationship("ip_namespace").get_peer(db=db)).id == namespace.id
    assert [call.change_set for call in recording_change_check.calls] == [
        ChangeSet(items=(ItemChange(node_id=node.id, kind=kind, action=PermissionAction.UPDATE, field="description"),))
    ]


async def test_object_conversion_calls_the_check_before_the_delete_and_after_the_create(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    schemas_conversion: dict[str, Any],
    default_permission_backend: None,
    recording_change_check: RecordingChangeCheck,
) -> None:
    """The create call reads the owners that the new node takes from the old node."""
    registry.schema.register_schema(schema=SchemaRoot(**schemas_conversion), branch=default_branch.name)
    default_branch.update_schema_hash()
    groups = {"network-na": (await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-na")).id}
    dataset = ChangeCheckDataset(branch=default_branch, session=await _create_session(db=db, groups=groups), groups={})
    refused_person = await add_node(db=db, kind="TestconvPerson1", name="refused")
    person = await add_node(db=db, kind="TestconvPerson1", name="converted")
    await set_owners(db=db, branch=default_branch, node_id=person.id, owner_ids=(groups["network-na"],))

    recording_change_check.refused_node_actions = {PermissionAction.DELETE}
    refused = await _run(db, dataset, CONVERT_PERSON, {"id": refused_person.id})
    recording_change_check.refused_node_actions = set()
    converted = await _run(db, dataset, CONVERT_PERSON, {"id": person.id})

    assert [error["message"] for error in _formatted_errors(refused)] == [
        "Only the owners can delete a node of TestconvPerson1"
    ]
    assert converted.errors is None
    assert converted.data
    new_id = converted.data["ConvertObjectType"]["node"]["id"]
    _, delete_call, create_call = recording_change_check.calls
    assert delete_call.change_set == ChangeSet(
        items=(ItemChange(node_id=person.id, kind="TestconvPerson1", action=PermissionAction.DELETE),)
    )
    assert delete_call.active_node_ids == {person.id}
    assert {(item.node_id, item.kind, item.action, item.field) for item in create_call.change_set.items} == {
        (new_id, "TestconvPerson2", PermissionAction.CREATE, None),
        (new_id, "TestconvPerson2", PermissionAction.CREATE, "name"),
        (new_id, "TestconvPerson2", PermissionAction.CREATE, "age"),
    }
    assert create_call.change_set.created_node_ids == (new_id,)
    assert create_call.active_node_ids == {new_id}
    assert create_call.owner_ids == {new_id: (groups["network-na"],)}
    assert [call.in_transaction for call in recording_change_check.calls] == [True, True, True]
    stored = await NodeManager.query(db=db, branch=default_branch, schema="TestconvPersonGeneric")
    assert {(node.get_attribute("name").value, node.get_kind()) for node in stored} == {
        ("refused", "TestconvPerson1"),
        ("converted", "TestconvPerson2"),
    }
