from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.ownership.models import HolderKey, StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.timestamp import Timestamp
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import USER_ID, add_node, create, read_node, run
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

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
    TestSiteCreate(data: {name: {value: $name}, parent: {id: $parent}}) { object { id } }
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


def ids(*node_ids: str) -> list[dict[str, str]]:
    return [{"id": node_id} for node_id in sorted(node_ids)]


def name(value: str, source_id: str | None, *source_ids: str) -> dict[str, Any]:
    return {"value": value, "source": {"id": source_id} if source_id else None, "sources": ids(*source_ids)}


@dataclass
class RefusedSourcesTestCase:
    name: str
    given: str | None
    """The key of the node that the input gives as its one source, or None for `sources: null`."""

    expected_message: str


REFUSED_SOURCES_TEST_CASES = [
    RefusedSourcesTestCase(name="null", given=None, expected_message="Sources must be a list at name.sources"),
    RefusedSourcesTestCase(
        name="kind_that_is_not_a_source_kind",
        given="site-not-a-source",
        expected_message=(
            "Only an account, an account group, a repository, a resource pool, a profile or an object template"
            " can be a source, not: {site} at name.sources"
        ),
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

    async def test_create_stores_the_sources_of_an_attribute(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str], tenant_id: str
    ) -> None:
        tenant = await read_node(
            db=db, branch=default_branch_scope_class, query=READ_TENANT, kind="TestTenant", node_id=tenant_id
        )

        assert tenant["name"] == name("tenant-a", None, sources["cmdb-sync"], sources["dc-emea"])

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

    async def test_sources_win_over_the_deprecated_source(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, sources: dict[str, str], tenant_id: str
    ) -> None:
        branch = default_branch_scope_class

        response = await self.update(
            db=db,
            branch=branch,
            tenant_id=tenant_id,
            value={"source": sources["cmdb-sync"], "sources": [{"id": sources["dc-emea"]}]},
        )

        expected = name("tenant-a", sources["dc-emea"], sources["dc-emea"])
        assert response == expected
        assert (await read_node(db=db, branch=branch, query=READ_TENANT, kind="TestTenant", node_id=tenant_id))[
            "name"
        ] == expected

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
        given = None if test_case.given is None else [{"id": sources[test_case.given]}]

        result = await graphql_query(
            query=UPDATE_TENANT,
            db=db,
            branch=branch,
            variables={"id": tenant_id, "name": {"value": "tenant-renamed", "sources": given}},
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
