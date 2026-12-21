from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.spec.object import ObjectFile

from infrahub.core.constants import InfrahubKind, PermissionAction
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import (
    NODE_HOLDER,
    NODE_SOURCES_HOLDER,
    NODE_TARGET_HOLDER,
    NODE_TARGET_SOURCES_HOLDER,
    HolderKey,
    HolderList,
    HolderVertex,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.models import Refusal
from infrahub.workers.dependencies import build_change_check
from tests.helpers.dependency_override import override_dependency
from tests.helpers.ownership import add_node, create_groups
from tests.helpers.schema import load_schema
from tests.helpers.schema.ownership import ROUTER_SCHEMA
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.change_check.models import ChangeSet
    from infrahub.permissions.manager import PermissionManager

ROUTER = "TestRouter"
ROUTER_PROFILE = "ProfileTestRouter"
ROUTER_TEMPLATE = "TemplateTestRouter"
GROUPS = ("dc-emea", "network-emea", "platform-team", "server-emea", "cmdb-sync")
ACCOUNT = "jdoe"


def _tags(vertex: HolderVertex = HolderVertex.FIELD_SET, holds: HolderList = HolderList.OWNERS) -> HolderKey:
    return HolderKey(vertex=vertex, holds=holds, identifier="router__tags", direction="bidirectional")


def _description(vertex: HolderVertex = HolderVertex.ATTRIBUTE, holds: HolderList = HolderList.OWNERS) -> HolderKey:
    return HolderKey(vertex=vertex, holds=holds, attribute="description")


def _object_file(kind: str, data: list[dict[str, Any]]) -> ObjectFile:
    return ObjectFile(
        location=Path("owners.yml"),
        content={"apiVersion": "infrahub.app/v1", "kind": "Object", "spec": {"kind": kind, "data": data}},
    )


async def _load(client: InfrahubClient, kind: str, data: list[dict[str, Any]]) -> None:
    """Load an object file the way `infrahubctl object load` does: check its format first, then save each node."""
    object_file = _object_file(kind=kind, data=data)
    await object_file.validate_format(client=client)
    await object_file.process(client=client)


async def _node_ids(db: InfrahubDatabase, branch: Branch, kind: str, names: list[str]) -> dict[str, str]:
    name_attribute = {ROUTER_PROFILE: "profile_name", ROUTER_TEMPLATE: "template_name"}.get(kind, "name")
    nodes = await NodeManager.query(db=db, branch=branch, schema=kind, filters={f"{name_attribute}__values": names})
    return {getattr(node, name_attribute).value: node.id for node in nodes}


@dataclass
class OwnersDataset:
    ids: dict[str, str]
    """The ID of each account group, of the account and of each loaded node, by name."""

    def names(self, owner_ids: tuple[str, ...] | None) -> tuple[str, ...] | None:
        names_by_id = {node_id: name for name, node_id in self.ids.items()}
        return (
            None if owner_ids is None else tuple(sorted(names_by_id.get(owner_id, owner_id) for owner_id in owner_ids))
        )

    async def stored(self, db: InfrahubDatabase, branch: Branch, name: str) -> dict[HolderKey, tuple[str, ...] | None]:
        """Return the owner and source lists that the graph stores for a node, by holder, with names in place of IDs."""
        node_id = self.ids[name]
        stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node_id], attributes=True)
        return {holder: self.names(state.owner_ids) for holder, state in stored[node_id].holders.items()}


@dataclass
class ObjectFileFormTestCase:
    name: str
    node: str
    expected: dict[HolderKey, tuple[str, ...] | None]
    """The lists that the graph stores once the fixture has loaded its files, with the names of the owners and the sources."""


OBJECT_FILE_FORM_TEST_CASES = [
    ObjectFileFormTestCase(
        name="plain_name_is_an_account_group",
        node="router-group",
        expected={NODE_HOLDER: ("dc-emea",)},
    ),
    ObjectFileFormTestCase(
        name="owners_left_out_keep_the_stored_owners",
        node="router-left-out",
        expected={NODE_HOLDER: ("dc-emea",)},
    ),
    ObjectFileFormTestCase(
        name="typed_form_with_an_hfid_list",
        node="router-typed",
        expected={NODE_HOLDER: ("dc-emea", "jdoe")},
    ),
    ObjectFileFormTestCase(name="empty_list_is_no_owner", node="router-no-owner", expected={NODE_HOLDER: ()}),
    ObjectFileFormTestCase(name="null_owners_inherit", node="router-inherit", expected={}),
    ObjectFileFormTestCase(
        name="sources_with_a_plain_name_and_an_hfid_string",
        node="router-sources",
        expected={NODE_SOURCES_HOLDER: ("cmdb-sync", "jdoe")},
    ),
    ObjectFileFormTestCase(name="null_sources_are_no_sources", node="router-null-sources", expected={}),
    ObjectFileFormTestCase(name="empty_sources_are_no_sources", node="router-empty-sources", expected={}),
    ObjectFileFormTestCase(
        name="field_owners_next_to_a_value_and_without_peers",
        node="router-fields",
        expected={_description(): (), _tags(): ("network-emea",)},
    ),
    ObjectFileFormTestCase(
        name="attribute_owners_without_a_value",
        node="router-attribute-owners",
        expected={_description(): ("network-emea",)},
    ),
    ObjectFileFormTestCase(
        name="profile_stores_its_owners_and_the_lists_it_gives",
        node="emea-routers",
        expected={
            NODE_HOLDER: ("platform-team",),
            NODE_TARGET_HOLDER: ("server-emea",),
            NODE_TARGET_SOURCES_HOLDER: ("cmdb-sync",),
            _description(vertex=HolderVertex.TARGET_SET): ("network-emea",),
            _description(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES): ("cmdb-sync",),
            _tags(vertex=HolderVertex.TARGET_SET): ("dc-emea",),
            _tags(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES): ("cmdb-sync",),
        },
    ),
    ObjectFileFormTestCase(
        name="template_stores_the_lists_it_gives",
        node="edge-router",
        expected={
            NODE_TARGET_HOLDER: ("server-emea",),
            NODE_TARGET_SOURCES_HOLDER: ("jdoe",),
            _description(vertex=HolderVertex.TARGET_SET): ("network-emea",),
            _description(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES): ("jdoe",),
            _tags(vertex=HolderVertex.TARGET_SET): ("dc-emea",),
            _tags(vertex=HolderVertex.TARGET_SET, holds=HolderList.SOURCES): ("jdoe",),
        },
    ),
]


class TestObjectFileOwners(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def dataset(
        self, db: InfrahubDatabase, default_branch: Branch, initialize_registry: None, client: InfrahubClient
    ) -> OwnersDataset:
        """Load the forms of the object file contract on routers, load some routers again, then load a profile and a template."""
        await load_schema(db=db, schema=ROUTER_SCHEMA, update_db=True)
        ids = await create_groups(db=db, names=GROUPS)
        ids[ACCOUNT] = (await add_node(db=db, kind=InfrahubKind.ACCOUNT, name=ACCOUNT, password="a-password")).id
        account = {"kind": InfrahubKind.ACCOUNT, "hfid": [ACCOUNT]}

        await _load(
            client=client,
            kind=ROUTER,
            data=[
                {"name": "router-group", "node_metadata": {"owners": ["dc-emea"]}},
                {"name": "router-left-out", "node_metadata": {"owners": ["dc-emea"]}},
                {"name": "router-typed", "node_metadata": {"owners": ["dc-emea", account]}},
                {"name": "router-no-owner", "node_metadata": {"owners": []}},
                {"name": "router-inherit", "node_metadata": {"owners": ["dc-emea"]}},
                {
                    "name": "router-sources",
                    "node_metadata": {"sources": ["cmdb-sync", {"kind": InfrahubKind.ACCOUNT, "hfid": ACCOUNT}]},
                },
                {"name": "router-null-sources", "node_metadata": {"sources": ["cmdb-sync"]}},
                {"name": "router-empty-sources", "node_metadata": {"sources": ["cmdb-sync"]}},
                {
                    "name": "router-fields",
                    "description": {"value": "Spare server", "owners": []},
                    "tags": {"owners": ["network-emea"]},
                },
                {"name": "router-attribute-owners", "description": {"owners": ["network-emea"]}},
            ],
        )
        await _load(
            client=client,
            kind=ROUTER,
            data=[
                {"name": "router-left-out", "description": {"value": "Changed without owners"}},
                {"name": "router-inherit", "node_metadata": {"owners": None}},
                {"name": "router-null-sources", "node_metadata": {"sources": None}},
                {"name": "router-empty-sources", "node_metadata": {"sources": []}},
            ],
        )
        await _load(
            client=client,
            kind=ROUTER_PROFILE,
            data=[
                {
                    "profile_name": "emea-routers",
                    "node_metadata": {
                        "owners": ["platform-team"],
                        "target_owners": ["server-emea"],
                        "target_sources": ["cmdb-sync"],
                    },
                    "description": {"value": "Managed by EMEA", "owners": ["network-emea"], "sources": ["cmdb-sync"]},
                    "tags": {"owners": ["dc-emea"], "sources": ["cmdb-sync"]},
                }
            ],
        )
        await _load(
            client=client,
            kind=ROUTER_TEMPLATE,
            data=[
                {
                    "template_name": "edge-router",
                    "node_metadata": {"target_owners": ["server-emea"], "target_sources": [account]},
                    "description": {"value": "Edge router", "owners": ["network-emea"], "sources": [account]},
                    "tags": {"owners": ["dc-emea"], "sources": [account]},
                }
            ],
        )

        routers = [case.node for case in OBJECT_FILE_FORM_TEST_CASES if case.node.startswith("router-")]
        ids |= await _node_ids(db=db, branch=default_branch, kind=ROUTER, names=routers)
        ids |= await _node_ids(db=db, branch=default_branch, kind=ROUTER_PROFILE, names=["emea-routers"])
        ids |= await _node_ids(db=db, branch=default_branch, kind=ROUTER_TEMPLATE, names=["edge-router"])
        return OwnersDataset(ids=ids)

    @pytest.mark.parametrize("test_case", OBJECT_FILE_FORM_TEST_CASES, ids=lambda test_case: test_case.name)
    async def test_object_file_form(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnersDataset, test_case: ObjectFileFormTestCase
    ) -> None:
        assert await dataset.stored(db=db, branch=default_branch, name=test_case.node) == test_case.expected

    async def test_load_without_owners_changes_the_node(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnersDataset
    ) -> None:
        router = await NodeManager.get_one(db=db, branch=default_branch, id=dataset.ids["router-left-out"])
        assert router is not None
        assert router.description.value == "Changed without owners"

    async def test_value_next_to_field_owners_is_stored(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnersDataset
    ) -> None:
        router = await NodeManager.get_one(db=db, branch=default_branch, id=dataset.ids["router-fields"])
        assert router is not None
        assert router.description.value == "Spare server"

    async def test_relationship_owners_alone_add_no_peers(
        self, db: InfrahubDatabase, default_branch: Branch, dataset: OwnersDataset
    ) -> None:
        router = await NodeManager.get_one(db=db, branch=default_branch, id=dataset.ids["router-fields"])
        assert router is not None
        assert await router.tags.get_peers(db=db) == {}

    async def test_plain_name_of_an_account_refuses_the_node(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: OwnersDataset
    ) -> None:
        with pytest.raises(GraphQLError, match=r"Owner not found: CoreAccountGroup \['jdoe'\]"):
            await _load(
                client=client, kind=ROUTER, data=[{"name": "router-account", "node_metadata": {"owners": [ACCOUNT]}}]
            )

        assert await _node_ids(db=db, branch=default_branch, kind=ROUTER, names=["router-account"]) == {}


@dataclass
class RefuseNamedRouters(ChangeCheckCommunity):
    """Refuse the creation of the routers that have one of the given names."""

    names: set[str] = field(default_factory=set)

    async def check(
        self, db: InfrahubDatabase, branch: Branch, permissions: PermissionManager, change_set: ChangeSet
    ) -> list[Refusal]:
        created = await NodeManager.get_many(db=db, branch=branch, ids=list(change_set.created_node_ids))
        return [
            Refusal(
                node_id=node.id,
                kind=node.get_kind(),
                node_label=node.name.value,
                field=None,
                action=PermissionAction.CREATE,
                message=f"Only the owners can create {node.name.value}",
            )
            for node in created.values()
            if node.get_kind() == ROUTER and node.name.value in self.names
        ]


class TestObjectFileRefusedNode(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def router_schema(self, db: InfrahubDatabase, initialize_registry: None) -> None:
        await load_schema(db=db, schema=ROUTER_SCHEMA, update_db=True)

    @pytest.fixture
    def refuse_second_router(self, dependency_provider: Provider) -> Generator[RefuseNamedRouters]:
        change_check = RefuseNamedRouters(names={"router-2"})
        with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
            yield change_check

    async def test_load_stops_at_the_refused_node(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        client: InfrahubClient,
        router_schema: None,
        refuse_second_router: RefuseNamedRouters,
    ) -> None:
        names = ["router-1", "router-2", "router-3"]

        with pytest.raises(GraphQLError, match=r"Only the owners can create router-2"):
            await _load(client=client, kind=ROUTER, data=[{"name": name} for name in names])

        assert set(await _node_ids(db=db, branch=default_branch, kind=ROUTER, names=names)) == {"router-1"}
