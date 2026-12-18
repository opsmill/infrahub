from __future__ import annotations

from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest
import ujson

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core import registry
from infrahub.core.constants import (
    GlobalPermissions,
    InfrahubKind,
    PermissionAction,
    PermissionDecision,
)
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql, graphql_query
from tests.helpers.ownership import SOURCES_FIELD, add_node, create, run
from tests.helpers.schema.ownership import GENERIC_PROFILE_SCHEMA, MIXED_SUPPORT_SCHEMA, OWNERSHIP_SCHEMA

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

SOURCE_FIELDS = "sources { id kind display_label hfid is_deleted }"

CREATE = """
mutation($name: String!, $metadata: NodeMetadataInput) {
    %(kind)sCreate(data: {name: {value: $name}, node_metadata: $metadata}) { object { id } }
}
"""

UPDATE_TENANT = """
mutation($id: String!, $metadata: NodeMetadataInput) {
    TestTenantUpdate(data: {id: $id, node_metadata: $metadata}) { ok }
}
"""

LIST = """
query($ids: [ID], $sources: [ID]) {
    %(kind)s(ids: $ids, node_metadata__sources__ids: $sources) {
        count
        edges { node { id } node_metadata { ownership { state owners { id } } %(fields)s } }
    }
}
"""

READ_OWNERSHIP = """
query($ids: [ID]) {
    TestTenant(ids: $ids) {
        edges {
            node { id }
            node_metadata {
                ownership {
                    state
                    origin
                    origin_node { id kind is_deleted }
                    owners { id kind display_label hfid is_deleted }
                }
            }
        }
    }
}
"""


async def create_with_sources(
    db: InfrahubDatabase, branch: Branch, kind: str, name: str, sources: list[str] | None = None
) -> str:
    metadata = None if sources is None else {"sources": [{"id": source_id} for source_id in sources]}
    return await create(db=db, branch=branch, query=CREATE % {"kind": kind}, kind=kind, name=name, metadata=metadata)


async def list_nodes(
    db: InfrahubDatabase, branch: Branch, kind: str = "TestTenant", **variables: Any
) -> tuple[int, dict[str, dict[str, Any]]]:
    """Return the count of the list and the `node_metadata` of each node of the page, by node ID."""
    data = await run(db=db, branch=branch, query=LIST % {"kind": kind, "fields": SOURCE_FIELDS}, variables=variables)
    edges = data[kind]["edges"]
    return data[kind]["count"], {edge["node"]["id"]: edge["node_metadata"] for edge in edges}


async def read_sources(db: InfrahubDatabase, branch: Branch, node_id: str) -> list[dict[str, Any]]:
    _, nodes = await list_nodes(db=db, branch=branch, ids=[node_id])
    return nodes[node_id]["sources"]


async def read_tenant_owners(
    db: InfrahubDatabase, branch: Branch, node_id: str, session: AccountSession | None = None
) -> list[dict[str, Any]]:
    data = await run(db=db, branch=branch, query=READ_OWNERSHIP, variables={"ids": [node_id]}, session=session)
    edges = data["TestTenant"]["edges"]
    return {edge["node"]["id"]: edge["node_metadata"]["ownership"]["owners"] for edge in edges}[node_id]


async def as_source(db: InfrahubDatabase, node: Node) -> dict[str, Any]:
    """Return a node as the `sources` field reads it."""
    return {
        "id": node.id,
        "kind": node.get_kind(),
        "display_label": await node.get_display_label(db=db),
        "hfid": await node.get_hfid(db=db),
        "is_deleted": False,
    }


def group_owner(group_id: str, name: str) -> dict[str, Any]:
    """Return an account group as the `owners` field reads it."""
    return {
        "id": group_id,
        "kind": InfrahubKind.ACCOUNTGROUP,
        "display_label": name,
        "hfid": [name],
        "is_deleted": False,
    }


@pytest.fixture(scope="class")
async def sources(
    db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_models_schema_scope_class: SchemaBranch
) -> dict[str, Node]:
    registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=default_branch_scope_class.name)
    registry.schema.register_schema(schema=MIXED_SUPPORT_SCHEMA, branch=default_branch_scope_class.name)
    registry.schema.register_schema(schema=GENERIC_PROFILE_SCHEMA, branch=default_branch_scope_class.name)
    default_branch_scope_class.update_schema_hash()
    return {
        "cmdb-sync": await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="cmdb-sync", password="a-password"),
        "dc-emea": await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-emea"),
        "infra-data": await add_node(
            db=db, kind=InfrahubKind.REPOSITORY, name="infra-data", location="git@example.com:infra-data.git"
        ),
    }


def listed(*nodes: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(nodes, key=itemgetter("id"))


UPDATE_GROUP = """
mutation($id: String!, $name: String!, $source: String!) {
    CoreAccountGroupUpdate(data: {id: $id, %(sources)s}) { ok }
}
"""

GROUP_SOURCES = """
query($id: ID!) {
    CoreAccountGroup(ids: [$id]) { edges { node { name { sources { id } } } node_metadata { sources { id } } } }
}
"""

ADD_PROFILE = """
mutation($id: String!, $profile: String!) {
    TestAwareThingUpdate(data: {id: $id, profiles: {peers: [{id: $profile}]}}) { ok }
}
"""

THING_SERIAL = """
query($id: ID!) {
    TestAwareThing(ids: [$id]) {
        edges { node { serial { value is_from_profile sources { id } } profiles { edges { node { id } } } } }
    }
}
"""

CREATE_THING = """
mutation($name: String!, $source: String!) {
    %(kind)sCreate(data: {name: {value: $name, source: $source}}) { ok }
}
"""

THING_SOURCES = """
query($name: String!) {
    %(kind)s(name__value: $name) { edges { node { name { sources { id } } } } }
}
"""

GIVE_FIELD_SOURCES = """
mutation($id: String!, $source: String!) {
    Profile%(kind)sUpdate(
        data: {id: $id, node_metadata: {target_field_sources: [{field: "%(field)s", sources: [{id: $source}]}]}}
    ) { ok }
}
"""

GIVE_SERIAL_SOURCES = GIVE_FIELD_SOURCES % {"kind": "TestAwareThing", "field": "serial"}

GIVEN_FIELD_SOURCES = """
query($id: ID!) {
    Profile%(kind)s(ids: [$id]) {
        edges { node_metadata { target_field_sources(fields: ["%(field)s"]) { field sources { id } } } }
    }
}
"""

RENAME = """
mutation($id: String!, $name: String!) {
    %(kind)sUpdate(data: {id: $id, name: {value: $name}}) { ok }
}
"""

FIELD_SOURCES = """
query($id: ID!) {
    %(kind)s(ids: [$id]) { edges { node { %(field)s { value sources { id } } } } }
}
"""

GIVE_NODE_SOURCES = """
mutation($id: String!, $source: String!) {
    Profile%(kind)sUpdate(data: {id: $id, node_metadata: {target_sources: [{id: $source}]}}) { ok }
}
"""

CREATE_WITH_PROFILE = """
mutation($name: String!, $profile: String!) {
    %(kind)sCreate(data: {name: {value: $name}, profiles: {peers: [{id: $profile}]}}) { object { id } }
}
"""

GROUPS_OF_A_SOURCE = """
query($source: ID!) {
    CoreAccountGroup(node_metadata__sources__ids: [$source]) { count }
}
"""


@dataclass
class SharedFieldCase:
    name: str
    kind: str
    """The kind of the node. The profile is of this kind, or of the generic of this kind."""
    profile_kind: str
    field: str


SHARED_FIELD_CASES = [
    SharedFieldCase(name="profile_of_the_kind", kind="TestAwareThing", profile_kind="TestAwareThing", field="serial"),
    SharedFieldCase(name="profile_of_a_generic", kind="TestSharedWidget", profile_kind="TestWidget", field="color"),
]


@dataclass
class BranchOnlySourceCase:
    name: str
    sources: str
    path: str


BRANCH_ONLY_SOURCE_CASES = [
    BranchOnlySourceCase(
        name="node_sources",
        sources="name: {value: $name}, node_metadata: {sources: [{id: $source}]}",
        path="node_metadata.sources",
    ),
    BranchOnlySourceCase(
        name="attribute_sources", sources="name: {value: $name, sources: [{id: $source}]}", path="name.sources"
    ),
    BranchOnlySourceCase(name="attribute_source", sources="name: {value: $name, source: $source}", path="name.source"),
]


class TestNodeSources:
    async def test_node_with_two_sources_matches_the_filter_on_one_and_shows_both(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        branch = default_branch_scope_class
        tenant_id = await create(
            db=db,
            branch=branch,
            query=CREATE % {"kind": "TestTenant"},
            kind="TestTenant",
            name="tenant-two-sources",
            metadata={
                "sources": [
                    {"kind": InfrahubKind.ACCOUNT, "hfid": ["cmdb-sync"]},
                    {"kind": InfrahubKind.REPOSITORY, "hfid": ["infra-data"]},
                ]
            },
        )
        other_id = await create_with_sources(
            db=db, branch=branch, kind="TestTenant", name="tenant-of-the-group", sources=[sources["dc-emea"].id]
        )

        count, by_repository = await list_nodes(
            db=db, branch=branch, ids=[tenant_id, other_id], sources=[sources["infra-data"].id]
        )

        assert count == 1
        assert list(by_repository) == [tenant_id]
        assert by_repository[tenant_id]["sources"] == listed(
            await as_source(db=db, node=sources["cmdb-sync"]), await as_source(db=db, node=sources["infra-data"])
        )

    async def test_sources_left_out_stay_and_null_or_empty_list_removes_them(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        branch = default_branch_scope_class
        source_ids = [sources["cmdb-sync"].id, sources["infra-data"].id]
        tenant_ids = [
            await create_with_sources(db=db, branch=branch, kind="TestTenant", name=f"tenant-cleared-{index}")
            for index in (1, 2)
        ]
        references = [{"id": source_id} for source_id in source_ids]
        for tenant_id in tenant_ids:
            await run(
                db=db,
                branch=branch,
                query=UPDATE_TENANT,
                variables={"id": tenant_id, "metadata": {"sources": references}},
            )
        owners = {"owners": [{"id": sources["dc-emea"].id}]}

        await run(db=db, branch=branch, query=UPDATE_TENANT, variables={"id": tenant_ids[0], "metadata": owners})
        _, kept = await list_nodes(db=db, branch=branch, ids=[tenant_ids[0]])
        await run(
            db=db, branch=branch, query=UPDATE_TENANT, variables={"id": tenant_ids[0], "metadata": {"sources": None}}
        )
        await run(
            db=db, branch=branch, query=UPDATE_TENANT, variables={"id": tenant_ids[1], "metadata": {"sources": []}}
        )
        _, cleared = await list_nodes(db=db, branch=branch, ids=tenant_ids)

        assert [source["id"] for source in kept[tenant_ids[0]]["sources"]] == sorted(source_ids)
        assert [cleared[tenant_id]["sources"] for tenant_id in tenant_ids] == [[], []]
        # An empty list of sources gives the node no "no owner" state.
        assert cleared[tenant_ids[0]]["ownership"] == {"state": "OWNERS", "owners": owners["owners"]}
        assert cleared[tenant_ids[1]]["ownership"] == {"state": "INHERIT", "owners": []}

    async def test_deleted_source_stays_in_the_list_as_deleted(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        branch = default_branch_scope_class
        group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="team-to-delete")
        tenant_id = await create_with_sources(
            db=db, branch=branch, kind="TestTenant", name="tenant-of-a-deleted-source", sources=[group.id]
        )

        await group.delete(db=db)

        assert await read_sources(db=db, branch=branch, node_id=tenant_id) == [
            {"id": group.id, "kind": None, "display_label": None, "hfid": None, "is_deleted": True}
        ]

    @pytest.mark.parametrize("case", BRANCH_ONLY_SOURCE_CASES, ids=lambda case: case.name)
    async def test_source_that_only_a_branch_holds_is_refused_and_changes_nothing(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        case: BranchOnlySourceCase,
    ) -> None:
        group_name = f"team-{case.name}"
        group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=group_name)
        branch = await create_branch(db=db, branch_name=f"feat-{case.name.replace('_', '-')}")
        profile = await Node.init(db=db, schema="ProfileBuiltinTag", branch=branch)
        await profile.new(db=db, profile_name=f"profile-{case.name}", description="given")
        await profile.save(db=db)

        result = await graphql_query(
            query=UPDATE_GROUP % {"sources": case.sources},
            db=db,
            branch=branch,
            variables={"id": group.id, "name": group_name, "source": profile.id},
        )

        assert [error.message for error in result.errors or []] == [
            f"Source not found on the default branch: {profile.id} at {case.path}"
        ]
        no_source = {"node": {"name": {"sources": []}}, "node_metadata": {"sources": []}}
        for read_branch in (default_branch_scope_class, branch):
            data = await run(db=db, branch=read_branch, query=GROUP_SOURCES, variables={"id": group.id})
            assert data["CoreAccountGroup"]["edges"] == [no_source]
        data = await run(
            db=db, branch=default_branch_scope_class, query=GROUPS_OF_A_SOURCE, variables={"source": profile.id}
        )
        assert data["CoreAccountGroup"]["count"] == 0

    async def test_source_that_the_default_branch_holds_is_accepted_on_a_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="team-default-branch-source")
        repository = sources["infra-data"]
        branch = await create_branch(db=db, branch_name="feat-default-branch-source")

        await run(
            db=db,
            branch=branch,
            query=UPDATE_GROUP
            % {"sources": "name: {value: $name, sources: [{id: $source}]}, node_metadata: {sources: [{id: $source}]}"},
            variables={"id": group.id, "name": group.name.value, "source": repository.id},
        )

        with_source = {
            "node": {"name": {"sources": [{"id": repository.id}]}},
            "node_metadata": {"sources": [{"id": repository.id}]},
        }
        for read_branch in (default_branch_scope_class, branch):
            data = await run(db=db, branch=read_branch, query=GROUP_SOURCES, variables={"id": group.id})
            assert data["CoreAccountGroup"]["edges"] == [with_source]

    async def test_profile_that_only_a_branch_holds_is_refused_on_a_shared_attribute_and_changes_nothing(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        thing = await add_node(db=db, kind="TestAwareThing", name="thing-of-a-branch-profile")
        branch = await create_branch(db=db, branch_name="feat-branch-profile")
        profile = await Node.init(db=db, schema="ProfileTestAwareThing", branch=branch)
        await profile.new(db=db, profile_name="profile-of-a-branch", serial="from-profile")
        await profile.save(db=db)

        result = await graphql_query(
            query=ADD_PROFILE, db=db, branch=branch, variables={"id": thing.id, "profile": profile.id}
        )

        assert [error.message for error in result.errors or []] == [
            f"Profile not found on the default branch: {profile.id} at serial.source"
        ]
        unchanged = {
            "node": {"serial": {"value": None, "is_from_profile": False, "sources": []}, "profiles": {"edges": []}}
        }
        for read_branch in (default_branch_scope_class, branch):
            data = await run(db=db, branch=read_branch, query=THING_SERIAL, variables={"id": thing.id})
            assert data["TestAwareThing"]["edges"] == [unchanged]

    async def test_profile_of_a_branch_with_given_sources_is_refused_on_a_shared_attribute(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session_admin_scope_class: AccountSession,
    ) -> None:
        thing = await add_node(db=db, kind="TestAwareThing", name="thing-of-a-branch-profile-list")
        branch = await create_branch(db=db, branch_name="feat-branch-profile-list")
        profile = await Node.init(db=db, schema="ProfileTestAwareThing", branch=branch)
        await profile.new(db=db, profile_name="profile-of-a-branch-list", serial="from-profile")
        await profile.save(db=db)
        await run(
            db=db,
            branch=branch,
            query=GIVE_SERIAL_SOURCES,
            variables={"id": profile.id, "source": sources["infra-data"].id},
            session=session_admin_scope_class,
        )

        result = await graphql_query(
            query=ADD_PROFILE, db=db, branch=branch, variables={"id": thing.id, "profile": profile.id}
        )

        assert [error.message for error in result.errors or []] == [
            f"Profile not found on the default branch: {profile.id} at serial.sources"
        ]
        unchanged = {
            "node": {"serial": {"value": None, "is_from_profile": False, "sources": []}, "profiles": {"edges": []}}
        }
        for read_branch in (default_branch_scope_class, branch):
            data = await run(db=db, branch=read_branch, query=THING_SERIAL, variables={"id": thing.id})
            assert data["TestAwareThing"]["edges"] == [unchanged]

    @pytest.mark.parametrize("case", SHARED_FIELD_CASES, ids=lambda case: case.name)
    async def test_profile_edit_on_a_branch_refuses_a_branch_only_source_for_a_branch_agnostic_field(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session_admin_scope_class: AccountSession,
        case: SharedFieldCase,
    ) -> None:
        profile = await add_node(
            db=db, kind=f"Profile{case.profile_kind}", profile_name=f"edit-{case.name}", **{case.field: "given"}
        )
        thing_id = await create(
            db=db,
            branch=default_branch_scope_class,
            query=CREATE_WITH_PROFILE % {"kind": case.kind},
            kind=case.kind,
            name=f"thing-{case.name}",
            profile=profile.id,
        )
        branch = await create_branch(db=db, branch_name=f"feat-edit-{case.name.replace('_', '-')}")
        template = await Node.init(db=db, schema="TemplateTestSite", branch=branch)
        await template.new(db=db, template_name=f"template-{case.name}")
        await template.save(db=db)

        refused = await graphql_query(
            query=GIVE_FIELD_SOURCES % {"kind": case.profile_kind, "field": case.field},
            db=db,
            branch=branch,
            variables={"id": profile.id, "source": template.id},
            service=await InfrahubServices.new(workflow=WorkflowLocalExecution()),
            account_session=session_admin_scope_class,
        )
        await run(db=db, branch=branch, query=RENAME % {"kind": case.kind}, variables={"id": thing_id, "name": "new"})

        assert [error.message for error in refused.errors or []] == [
            f"Source not found on the default branch: {template.id} at node_metadata.target_field_sources.sources"
        ]
        given = await run(
            db=db,
            branch=branch,
            query=GIVEN_FIELD_SOURCES % {"kind": case.profile_kind, "field": case.field},
            variables={"id": profile.id},
        )
        assert given[f"Profile{case.profile_kind}"]["edges"] == [
            {"node_metadata": {"target_field_sources": [{"field": case.field, "sources": []}]}}
        ]
        data = await run(
            db=db,
            branch=branch,
            query=FIELD_SOURCES % {"kind": case.kind, "field": case.field},
            variables={"id": thing_id},
        )
        assert data[case.kind]["edges"] == [{"node": {case.field: {"value": "given", "sources": [{"id": profile.id}]}}}]

    async def test_given_source_deleted_on_the_default_branch_stays_in_the_list_on_a_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session_admin_scope_class: AccountSession,
    ) -> None:
        group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="team-of-a-deleted-given-source")
        profile = await add_node(
            db=db, kind="ProfileTestAwareThing", profile_name="profile-of-a-deleted-source", serial="from-profile"
        )
        await run(
            db=db,
            branch=default_branch_scope_class,
            query=GIVE_SERIAL_SOURCES,
            variables={"id": profile.id, "source": group.id},
            session=session_admin_scope_class,
        )
        await group.delete(db=db)
        things = {
            name: await add_node(db=db, kind="TestAwareThing", name=f"thing-of-a-deleted-source-{name}")
            for name in ("main", "branch")
        }
        branch = await create_branch(db=db, branch_name="feat-deleted-given-source")

        for write_branch, thing in ((default_branch_scope_class, things["main"]), (branch, things["branch"])):
            await run(db=db, branch=write_branch, query=ADD_PROFILE, variables={"id": thing.id, "profile": profile.id})

            data = await run(db=db, branch=write_branch, query=THING_SERIAL, variables={"id": thing.id})
            serial = data["TestAwareThing"]["edges"][0]["node"]["serial"]
            assert {source["id"] for source in serial["sources"]} == {group.id, profile.id}

    async def test_profile_of_a_branch_gives_a_branch_only_source_to_a_branch_aware_node(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session_admin_scope_class: AccountSession,
    ) -> None:
        thing = await add_node(db=db, kind="TestAwareThing", name="thing-with-branch-only-node-sources")
        branch = await create_branch(db=db, branch_name="feat-branch-only-node-sources")
        profile = await Node.init(db=db, schema="ProfileTestAwareThing", branch=branch)
        await profile.new(db=db, profile_name="profile-for-node-sources")
        await profile.save(db=db)
        template = await Node.init(db=db, schema="TemplateTestSite", branch=branch)
        await template.new(db=db, template_name="template-for-node-sources")
        await template.save(db=db)
        await run(
            db=db,
            branch=branch,
            query=GIVE_NODE_SOURCES % {"kind": "TestAwareThing"},
            variables={"id": profile.id, "source": template.id},
            session=session_admin_scope_class,
        )

        await run(
            db=db,
            branch=branch,
            query=ADD_PROFILE,
            variables={"id": thing.id, "profile": profile.id},
            session=session_admin_scope_class,
        )

        _, nodes = await list_nodes(db=db, branch=branch, kind="TestAwareThing", ids=[thing.id])
        assert {source["id"] for source in nodes[thing.id]["sources"]} == {template.id, profile.id}
        _, nodes = await list_nodes(db=db, branch=default_branch_scope_class, kind="TestAwareThing", ids=[thing.id])
        assert nodes[thing.id]["sources"] == []

    async def test_create_on_a_branch_refuses_a_branch_only_source_only_for_a_branch_agnostic_node(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, Node]
    ) -> None:
        branch = await create_branch(db=db, branch_name="feat-create-with-a-branch-source")
        tag = await Node.init(db=db, schema=InfrahubKind.TAG, branch=branch)
        await tag.new(db=db, name="tag-of-a-branch")
        await tag.save(db=db)
        variables = {"name": "thing-with-a-branch-source", "source": tag.id}

        refused = await graphql_query(
            query=CREATE_THING % {"kind": "TestSharedThing"}, db=db, branch=branch, variables=variables
        )
        await run(db=db, branch=branch, query=CREATE_THING % {"kind": "TestAwareThing"}, variables=variables)

        assert [error.message for error in refused.errors or []] == [
            f"Source not found on the default branch: {tag.id} at name.source"
        ]
        for read_branch in (default_branch_scope_class, branch):
            data = await run(
                db=db, branch=read_branch, query=THING_SOURCES % {"kind": "TestSharedThing"}, variables=variables
            )
            assert data["TestSharedThing"]["edges"] == []
        data = await run(db=db, branch=branch, query=THING_SOURCES % {"kind": "TestAwareThing"}, variables=variables)
        assert data["TestAwareThing"]["edges"] == [{"node": {"name": {"sources": [{"id": tag.id}]}}}]

    async def test_create_on_a_branch_refuses_a_branch_only_profile_list_only_for_a_branch_agnostic_node(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = await create_branch(db=db, branch_name="feat-create-with-a-profile")
        profiles: dict[str, Node] = {}
        for case in SHARED_FIELD_CASES:
            profile = await Node.init(db=db, schema=f"Profile{case.profile_kind}", branch=branch)
            await profile.new(db=db, profile_name=f"new-{case.name}", **{case.field: "from-profile"})
            await profile.save(db=db)
            await run(
                db=db,
                branch=branch,
                query=GIVE_FIELD_SOURCES % {"kind": case.profile_kind, "field": case.field},
                variables={"id": profile.id, "source": sources["infra-data"].id},
                session=session_admin_scope_class,
            )
            profiles[case.kind] = profile

        refused = await graphql_query(
            query=CREATE_WITH_PROFILE % {"kind": "TestSharedWidget"},
            db=db,
            branch=branch,
            variables={"name": "widget-of-a-branch-profile", "profile": profiles["TestSharedWidget"].id},
        )
        thing_id = await create(
            db=db,
            branch=branch,
            query=CREATE_WITH_PROFILE % {"kind": "TestAwareThing"},
            kind="TestAwareThing",
            name="new-thing-of-a-branch-profile",
            profile=profiles["TestAwareThing"].id,
        )

        assert [error.message for error in refused.errors or []] == [
            f"Profile not found on the default branch: {profiles['TestSharedWidget'].id} at color.sources"
        ]
        for read_branch in (default_branch_scope_class, branch):
            data = await run(
                db=db,
                branch=read_branch,
                query=THING_SOURCES % {"kind": "TestSharedWidget"},
                variables={"name": "widget-of-a-branch-profile"},
            )
            assert data["TestSharedWidget"]["edges"] == []
        data = await run(db=db, branch=branch, query=THING_SERIAL, variables={"id": thing_id})
        serial = data["TestAwareThing"]["edges"][0]["node"]["serial"]
        assert serial["value"] == "from-profile"
        assert {source["id"] for source in serial["sources"]} == {
            sources["infra-data"].id,
            profiles["TestAwareThing"].id,
        }


class TestNodeSourcesPermissions:
    @pytest.fixture(scope="class")
    async def session(
        self, db: InfrahubDatabase, sources: dict[str, Node], default_permission_backend_scope_class: None
    ) -> AccountSession:
        """The session of an account with all permissions on the `Test` namespace and on the default branch only."""
        object_permission = await add_node(
            db=db,
            kind=InfrahubKind.OBJECTPERMISSION,
            namespace="Test",
            name="*",
            action=PermissionAction.ANY.value,
            decision=PermissionDecision.ALLOW_ALL.value,
        )
        branch_permission = await add_node(
            db=db,
            kind=InfrahubKind.GLOBALPERMISSION,
            action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value,
            decision=PermissionDecision.ALLOW_ALL.value,
        )
        role = await add_node(
            db=db,
            kind=InfrahubKind.ACCOUNTROLE,
            name="test-namespace",
            permissions=[object_permission, branch_permission],
        )
        account = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="importer", password="a-password")
        await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="importers", roles=[role], members=[account])
        return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)

    @staticmethod
    async def check_permissions(
        db: InfrahubDatabase,
        branch: Branch,
        session: AccountSession,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> None:
        """Run the permission checks of a GraphQL request."""
        gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=query,
            query_variables=variables,
            schema=gql_params.schema,
            branch=branch,
            schema_branch=registry.schema.get_schema_branch(name=branch.name),
        )
        await build_graphql_query_permission_checker().check(
            db=db, account_session=session, analyzed_query=analyzed_query, query_parameters=gql_params, branch=branch
        )

    async def test_user_without_view_permission_on_account_groups_views_the_owners(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        group = sources["dc-emea"]
        tenant_id = await create(
            db=db,
            branch=branch,
            query=CREATE % {"kind": "TestTenant"},
            kind="TestTenant",
            name="tenant-read-by-a-user",
            metadata={"owners": [{"id": group.id}]},
        )

        with pytest.raises(PermissionDeniedError, match=r":AccountGroup:view:"):
            await self.check_permissions(
                db=db,
                branch=branch,
                session=session,
                query="query { CoreAccountGroup { edges { node { name { value } } } } }",
            )
        await self.check_permissions(
            db=db, branch=branch, session=session, query=READ_OWNERSHIP, variables={"ids": [tenant_id]}
        )

        assert await read_tenant_owners(db=db, branch=branch, node_id=tenant_id, session=session) == [
            group_owner(group_id=group.id, name="dc-emea")
        ]

    @pytest.mark.usefixtures("community_change_check")
    async def test_user_with_update_permission_changes_owners_and_sources_and_the_event_records_old_and_new_sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, Node],
        session: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        network = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-emea")
        tenant_id = await create(
            db=db,
            branch=branch,
            query=CREATE % {"kind": "TestTenant"},
            kind="TestTenant",
            name="tenant-changed-by-a-user",
            metadata={"owners": [{"id": sources["dc-emea"].id}], "sources": [{"id": sources["cmdb-sync"].id}]},
        )
        new_ids = sorted([sources["infra-data"].id, sources["dc-emea"].id])
        variables = {
            "id": tenant_id,
            "metadata": {
                "owners": [{"id": network.id}],
                "sources": [{"id": source_id} for source_id in new_ids],
            },
        }
        event_service = MemoryInfrahubEvent()
        service = await InfrahubServices.new(event=event_service, workflow=WorkflowLocalExecution())
        gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=session)

        await self.check_permissions(db=db, branch=branch, session=session, query=UPDATE_TENANT, variables=variables)
        result = await graphql(
            schema=gql_params.schema,
            source=UPDATE_TENANT,
            context_value=gql_params.context,
            variable_values=variables,
        )
        assert result.errors is None, result.errors
        assert gql_params.context.background
        await gql_params.context.background()

        assert await read_tenant_owners(db=db, branch=branch, node_id=tenant_id) == [
            group_owner(group_id=network.id, name="network-emea")
        ]
        assert [source["id"] for source in await read_sources(db=db, branch=branch, node_id=tenant_id)] == new_ids
        assert len(event_service.events) == 1
        change = event_service.events[0].changelog.attributes[SOURCES_FIELD]
        assert (change.value, change.value_previous) == (
            ujson.dumps(new_ids),
            ujson.dumps([sources["cmdb-sync"].id]),
        )
