from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.ownership.models import HolderKey, StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.timestamp import Timestamp
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql, graphql_query
from tests.helpers.ownership import USER_ID, add_node, create, read_node, run
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent

NAME = "name { value source { id } sources { id } }"

CREATE_TENANT = """
mutation($name: TextAttributeCreate) {
    TestTenantCreate(data: {name: $name}) { object { id %(name)s } }
}
""" % {"name": NAME}

UPDATE_TENANT = """
mutation($id: String!, $name: TextAttributeUpdate) {
    TestTenantUpdate(data: {id: $id, name: $name}) { object { %(name)s } }
}
""" % {"name": NAME}

READ_TENANT = """
query($ids: [ID]) {
    TestTenant(ids: $ids) { edges { node { %(name)s } } }
}
""" % {"name": NAME}

CREATE_TOP_SITE = """
mutation($name: String!) {
    TestSiteCreate(data: {name: {value: $name}}) { object { id } }
}
"""

CREATE_SITE = """
mutation($name: String!, $parent: String!) {
    TestSiteCreate(data: {name: {value: $name}, parent: {peer: {id: $parent}}}) { object { id } }
}
"""

READ_SITE = """
query($ids: [ID]) {
    TestSite(ids: $ids) {
        edges {
            node {
                name { sources { id } }
                parent { sources { id } }
                children { count sources { id } edges { sources { id } node { id } } }
            }
        }
    }
}
"""

READ_SITE_PARENT_AND_PEER = """
query($ids: [ID]) {
    TestSite(ids: $ids) { edges { node { parent { sources { id } node { id } } } } }
}
"""

CREATE_TENANT_WITH_LIST_AND_DEPRECATED = """
mutation($name: String!, $deprecated: String!, $list: [MetadataNodeInput!]) {
    TestTenantCreate(data: {name: {value: $name, %(field)s: $deprecated, %(field)ss: $list}}) { object { id } }
}
"""

UPDATE_TENANT_WITH_LIST_AND_DEPRECATED = """
mutation($id: String!, $deprecated: String!, $list: [MetadataNodeInput!]) {
    TestTenantUpdate(data: {id: $id, name: {%(field)s: $deprecated, %(field)ss: $list}}) {
        object { name { value %(read)s } }
    }
}
"""

READ_TENANT_NAME = """
query($ids: [ID]) {
    TestTenant(ids: $ids) { edges { node { name { value %(read)s } } } }
}
"""


def ids(*node_ids: str) -> list[dict[str, str]]:
    return [{"id": node_id} for node_id in sorted(node_ids)]


def name(value: str, source_id: str | None, *source_ids: str) -> dict[str, Any]:
    return {"value": value, "source": {"id": source_id} if source_id else None, "sources": ids(*source_ids)}


async def run_with_events(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, query: str, variables: dict[str, Any]
) -> tuple[dict[str, Any], list[InfrahubEvent]]:
    """Run a mutation, and return its data and the events that it sends."""
    event_service = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=event_service, workflow=WorkflowLocalExecution())
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=session)
    result = await graphql(
        schema=gql_params.schema, source=query, context_value=gql_params.context, variable_values=variables
    )
    assert result.errors is None, result.errors
    assert result.data
    assert gql_params.context.background
    await gql_params.context.background()
    return result.data, event_service.events


@dataclass
class RefusedSourcesTestCase:
    name: str
    given: str
    """The key of the node that the input gives as its one source."""

    expected_message: str


REFUSED_SOURCES_TEST_CASES = [
    RefusedSourcesTestCase(
        name="kind_that_is_not_a_source_kind",
        given="site-not-a-source",
        expected_message=(
            "Only an account, an account group, a repository, a resource pool, a profile or an object template"
            " can be a source, not: {site} at name.sources"
        ),
    ),
]


@dataclass
class ListOverDeprecatedInputTestCase:
    name: str
    field: str
    """The deprecated input, which gives one node. The list input has the same name with an `s`."""

    read: str
    """What the update response and the read select of the attribute, next to its value."""

    expected_read: Callable[[str], dict[str, Any]]
    """What the update response and the read give, from the ID of the one node that the list input gives."""


LIST_OVER_DEPRECATED_INPUT_TEST_CASES = [
    ListOverDeprecatedInputTestCase(
        name="owners_over_owner",
        field="owner",
        read="owner { id } ownership { owners { id } }",
        expected_read=lambda node_id: {"owner": {"id": node_id}, "ownership": {"owners": [{"id": node_id}]}},
    ),
    ListOverDeprecatedInputTestCase(
        name="sources_over_source",
        field="source",
        read="source { id } sources { id }",
        expected_read=lambda node_id: {"source": {"id": node_id}, "sources": [{"id": node_id}]},
    ),
]


class TestFieldSources:
    @pytest.fixture(scope="class")
    async def sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=default_branch_scope_class.name)
        default_branch_scope_class.update_schema_hash()
        nodes = {
            "cmdb-sync": await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="cmdb-sync", password="a-password"),
            "dc-emea": await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-emea"),
            "security": await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="security"),
            "dc-apac": await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-apac"),
            "infra-data": await add_node(
                db=db, kind=InfrahubKind.REPOSITORY, name="infra-data", location="git@example.com:infra-data.git"
            ),
            "site-not-a-source": await add_node(db=db, kind="TestSite", name="site-not-a-source"),
        }
        return {key: node.id for key, node in nodes.items()}

    @pytest.fixture(scope="class")
    async def tenant_id(self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str]) -> str:
        data = await run(
            db=db,
            branch=default_branch_scope_class,
            query=CREATE_TENANT,
            variables={
                "name": {"value": "tenant-a", "sources": [{"id": sources["cmdb-sync"]}, {"id": sources["dc-emea"]}]}
            },
        )
        tenant = data["TestTenantCreate"]["object"]
        assert tenant["name"] == name("tenant-a", None, sources["cmdb-sync"], sources["dc-emea"])
        return tenant["id"]

    async def update(
        self, db: InfrahubDatabase, branch: Branch, tenant_id: str, value: dict[str, Any]
    ) -> dict[str, Any]:
        data = await run(db=db, branch=branch, query=UPDATE_TENANT, variables={"id": tenant_id, "name": value})
        return data["TestTenantUpdate"]["object"]["name"]

    async def test_one_source_is_also_the_deprecated_source(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str], tenant_id: str
    ) -> None:
        branch = default_branch_scope_class

        response = await self.update(
            db=db, branch=branch, tenant_id=tenant_id, value={"sources": [{"id": sources["infra-data"]}]}
        )

        expected = name("tenant-a", sources["infra-data"], sources["infra-data"])
        assert response == expected
        assert (await read_node(db=db, branch=branch, query=READ_TENANT, kind="TestTenant", node_id=tenant_id))[
            "name"
        ] == expected

    async def test_update_gives_again_a_deleted_source_that_the_attribute_stores(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str]
    ) -> None:
        branch = default_branch_scope_class
        deleted = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="source-to-delete")
        data = await run(
            db=db,
            branch=branch,
            query=CREATE_TENANT,
            variables={"name": {"value": "tenant-of-a-deleted-source", "sources": [{"id": deleted.id}]}},
        )
        tenant_id = data["TestTenantCreate"]["object"]["id"]
        await deleted.delete(db=db)

        response = await self.update(
            db=db,
            branch=branch,
            tenant_id=tenant_id,
            value={"sources": [{"id": deleted.id}, {"id": sources["security"]}]},
        )

        assert response["sources"] == ids(deleted.id, sources["security"])

    @pytest.mark.parametrize(
        "test_case", [pytest.param(tc, id=tc.name) for tc in LIST_OVER_DEPRECATED_INPUT_TEST_CASES]
    )
    async def test_list_input_wins_over_the_deprecated_input_and_is_written_once(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, str],
        session_admin_scope_class: AccountSession,
        test_case: ListOverDeprecatedInputTestCase,
    ) -> None:
        branch = default_branch_scope_class
        first, ignored, given = sources["dc-emea"], sources["security"], sources["dc-apac"]
        tenant_name = f"tenant-{test_case.name}"
        texts = {"field": test_case.field, "read": test_case.read}

        created, created_events = await run_with_events(
            db=db,
            branch=branch,
            session=session_admin_scope_class,
            query=CREATE_TENANT_WITH_LIST_AND_DEPRECATED % texts,
            variables={"name": tenant_name, "deprecated": ignored, "list": [{"id": first}]},
        )
        tenant_id = created["TestTenantCreate"]["object"]["id"]
        updated, updated_events = await run_with_events(
            db=db,
            branch=branch,
            session=session_admin_scope_class,
            query=UPDATE_TENANT_WITH_LIST_AND_DEPRECATED % texts,
            variables={"id": tenant_id, "deprecated": ignored, "list": [{"id": given}]},
        )

        expected = {"value": tenant_name} | test_case.expected_read(given)
        assert updated["TestTenantUpdate"]["object"]["name"] == expected
        assert (
            await read_node(db=db, branch=branch, query=READ_TENANT_NAME % texts, kind="TestTenant", node_id=tenant_id)
        )["name"] == expected
        # A write of the deprecated input before the list input would change the values that the changelog records.
        assert [
            {
                prop_name: (change.value, change.value_previous)
                for prop_name, change in event.changelog.attributes["name"].properties.items()
            }
            for event in created_events + updated_events
            if isinstance(event, NodeMutatedEvent)
        ] == [{"is_protected": (False, None), test_case.field: (first, None)}, {test_case.field: (given, first)}]

    async def test_empty_sources_remove_every_source(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str], tenant_id: str
    ) -> None:
        branch = default_branch_scope_class

        response = await self.update(db=db, branch=branch, tenant_id=tenant_id, value={"sources": []})

        assert response == name("tenant-a", None)
        assert (await read_node(db=db, branch=branch, query=READ_TENANT, kind="TestTenant", node_id=tenant_id))[
            "name"
        ] == name("tenant-a", None)

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_SOURCES_TEST_CASES])
    async def test_refused_sources_change_nothing(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        sources: dict[str, str],
        tenant_id: str,
        test_case: RefusedSourcesTestCase,
    ) -> None:
        branch = default_branch_scope_class
        await self.update(db=db, branch=branch, tenant_id=tenant_id, value={"sources": [{"id": sources["infra-data"]}]})

        result = await graphql_query(
            query=UPDATE_TENANT,
            db=db,
            branch=branch,
            variables={
                "id": tenant_id,
                "name": {"value": "tenant-renamed", "sources": [{"id": sources[test_case.given]}]},
            },
        )

        assert [error.message for error in result.errors or []] == [
            test_case.expected_message.format(site=sources["site-not-a-source"])
        ]
        assert (await read_node(db=db, branch=branch, query=READ_TENANT, kind="TestTenant", node_id=tenant_id))[
            "name"
        ] == name("tenant-a", sources["infra-data"], sources["infra-data"])

    async def test_relationships_give_their_sources_with_and_without_peers(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str]
    ) -> None:
        branch = default_branch_scope_class
        top_id = await create(db, branch, CREATE_TOP_SITE, "TestSite", name="site-top")
        child_id = await create(db, branch, CREATE_SITE, "TestSite", name="site-child", parent=top_id)
        schema = registry.schema.get(name="TestSite", branch=branch, duplicate=False)
        repository = OwnershipRepository(db=db, branch=branch, at=None)
        written = (
            (top_id, "children", (sources["cmdb-sync"], sources["infra-data"])),
            (top_id, "parent", (sources["dc-emea"],)),
            (child_id, "parent", (sources["infra-data"],)),
        )
        for node_id, field_name, source_ids in written:
            holder = HolderKey.for_field(schema=schema, field_name=field_name)
            assert holder is not None
            await repository.write(
                node_id=node_id,
                holder=holder.sources(),
                state=StoredOwnerState(owner_ids=source_ids),
                write_branch=branch,
                at=Timestamp(),
                user_id=USER_ID,
            )

        top = await read_node(db=db, branch=branch, query=READ_SITE, kind="TestSite", node_id=top_id)
        child = await read_node(db=db, branch=branch, query=READ_SITE, kind="TestSite", node_id=child_id)
        child_parent = await read_node(
            db=db, branch=branch, query=READ_SITE_PARENT_AND_PEER, kind="TestSite", node_id=child_id
        )

        top_children_sources = ids(sources["cmdb-sync"], sources["infra-data"])
        assert top == {
            "name": {"sources": []},
            "parent": {"sources": ids(sources["dc-emea"])},
            "children": {
                "count": 1,
                "sources": top_children_sources,
                "edges": [{"sources": top_children_sources, "node": {"id": child_id}}],
            },
        }
        assert child == {
            "name": {"sources": []},
            "parent": {"sources": ids(sources["infra-data"])},
            "children": {"count": 0, "sources": [], "edges": []},
        }
        assert child_parent == {"parent": {"sources": ids(sources["infra-data"]), "node": {"id": top_id}}}
