from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import create, create_groups, run
from tests.helpers.schema.ownership import ROUTER_SCHEMA

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ROUTER, ROUTER_PROFILE, ROUTER_TEMPLATE = "TestRouter", "ProfileTestRouter", "TemplateTestRouter"

READ_GIVEN_SOURCES = """
query($ids: [ID], $fields: [String!]) {
    %(kind)s(ids: $ids) {
        edges {
            node_metadata {
                sources { id }
                target_sources { id }
                target_field_sources(fields: $fields) { field sources { id } }
            }
        }
    }
}
"""

CREATE_PROFILE = """
mutation($name: String!, $metadata: NodeMetadataInput) {
    ProfileTestRouterCreate(data: {profile_name: {value: $name}, node_metadata: $metadata}) { object { id } }
}
"""

UPDATE_PROFILE = """
mutation($id: String!, $metadata: NodeMetadataInput) {
    ProfileTestRouterUpdate(data: {id: $id, node_metadata: $metadata}) { ok }
}
"""

CREATE_TEMPLATE = """
mutation($name: String!, $metadata: NodeMetadataInput) {
    TemplateTestRouterCreate(data: {template_name: {value: $name}, node_metadata: $metadata}) { object { id } }
}
"""

CREATE_ROUTER = """
mutation($name: String!, $metadata: NodeMetadataInput) {
    TestRouterCreate(data: {name: {value: $name}, node_metadata: $metadata}) { object { id } }
}
"""


def ids(*node_ids: str) -> list[dict[str, str]]:
    return [{"id": node_id} for node_id in sorted(node_ids)]


def field_sources(*fields: tuple[str, list[str]]) -> list[dict[str, Any]]:
    return [{"field": name, "sources": ids(*source_ids)} for name, source_ids in fields]


async def read_given_sources(
    db: InfrahubDatabase, branch: Branch, kind: str, node_id: str, fields: list[str] | None
) -> dict[str, Any]:
    data = await run(
        db=db, branch=branch, query=READ_GIVEN_SOURCES % {"kind": kind}, variables={"ids": [node_id], "fields": fields}
    )
    edges = data[kind]["edges"]
    assert len(edges) == 1
    return edges[0]["node_metadata"]


async def run_refused(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, query: str, variables: dict[str, Any]
) -> str:
    service = await InfrahubServices.new(workflow=WorkflowLocalExecution())
    result = await graphql_query(
        query=query, db=db, branch=branch, variables=variables, service=service, account_session=session
    )
    assert result.errors
    return result.errors[0].message


@dataclass
class RefusedGivenSourcesTestCase:
    name: str
    query: str
    node_metadata: dict[str, Any]
    expected_message: str


REFUSED_GIVEN_SOURCES_TEST_CASES = [
    RefusedGivenSourcesTestCase(
        name="target_sources_on_a_kind_that_is_not_a_profile_or_an_object_template",
        query=CREATE_ROUTER,
        node_metadata={"target_sources": []},
        expected_message=(
            "Only a profile or an object template gives sources to its nodes, not: TestRouter"
            " at node_metadata.target_sources"
        ),
    ),
    RefusedGivenSourcesTestCase(
        name="target_field_sources_on_a_kind_that_is_not_a_profile_or_an_object_template",
        query=CREATE_ROUTER,
        node_metadata={"target_field_sources": [{"field": "description", "sources": []}]},
        expected_message=(
            "Only a profile or an object template gives sources to its nodes, not: TestRouter"
            " at node_metadata.target_field_sources"
        ),
    ),
    *(
        RefusedGivenSourcesTestCase(
            name=f"profile_gives_sources_to_{name}",
            query=CREATE_PROFILE,
            node_metadata={"target_field_sources": [{"field": field, "sources": []}]},
            expected_message=(
                f"{field} is not an attribute or a relationship that ProfileTestRouter sets"
                " at node_metadata.target_field_sources"
            ),
        )
        for name, field in (
            ("a_unique_attribute", "name"),
            ("an_attribute_of_the_profile", "profile_name"),
            ("a_group_relationship_of_the_profile", "member_of_groups"),
            ("an_unknown_field", "unknown"),
        )
    ),
    RefusedGivenSourcesTestCase(
        name="template_gives_sources_to_a_unique_attribute",
        query=CREATE_TEMPLATE,
        node_metadata={"target_field_sources": [{"field": "name", "sources": []}]},
        expected_message=(
            "name is not an attribute or a relationship that TemplateTestRouter sets"
            " at node_metadata.target_field_sources"
        ),
    ),
]


class TestTargetSources:
    @pytest.fixture(scope="class")
    async def groups(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        registry.schema.register_schema(schema=ROUTER_SCHEMA, branch=default_branch_scope_class.name)
        default_branch_scope_class.update_schema_hash()
        return await create_groups(db=db)

    async def test_profile_gives_sources_apart_from_its_own_sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        profile_id = await create(
            db=db,
            branch=branch,
            query=CREATE_PROFILE,
            kind=ROUTER_PROFILE,
            session=session_admin_scope_class,
            name="profile-gives-sources",
            metadata={
                "sources": [{"id": groups["security"]}],
                "target_sources": [{"kind": InfrahubKind.ACCOUNTGROUP, "hfid": ["dc-emea"]}],
                "target_field_sources": [
                    {"field": "description", "sources": [{"id": groups["network-emea"]}]},
                    {"field": "tags", "sources": [{"id": groups["dc-emea"]}, {"id": groups["security"]}]},
                ],
            },
        )

        assert await read_given_sources(db, branch, ROUTER_PROFILE, profile_id, fields=None) == {
            "sources": ids(groups["security"]),
            "target_sources": ids(groups["dc-emea"]),
            "target_field_sources": field_sources(
                ("name", []),
                ("description", [groups["network-emea"]]),
                ("tags", [groups["dc-emea"], groups["security"]]),
                ("object_template", []),
                ("profiles", []),
                ("member_of_groups", []),
                ("subscriber_of_groups", []),
            ),
        }
        assert await read_given_sources(db, branch, ROUTER_PROFILE, profile_id, fields=["tags"]) == {
            "sources": ids(groups["security"]),
            "target_sources": ids(groups["dc-emea"]),
            "target_field_sources": field_sources(("tags", [groups["dc-emea"], groups["security"]])),
        }

    async def test_template_gives_sources_to_its_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        template_id = await create(
            db=db,
            branch=branch,
            query=CREATE_TEMPLATE,
            kind=ROUTER_TEMPLATE,
            session=session_admin_scope_class,
            name="template-gives-sources",
            metadata={
                "target_sources": [{"id": groups["dc-emea"]}],
                "target_field_sources": [{"field": "description", "sources": [{"id": groups["security"]}]}],
            },
        )

        assert await read_given_sources(db, branch, ROUTER_TEMPLATE, template_id, fields=["description", "tags"]) == {
            "sources": [],
            "target_sources": ids(groups["dc-emea"]),
            "target_field_sources": field_sources(("description", [groups["security"]]), ("tags", [])),
        }

    @pytest.mark.parametrize("no_source", [pytest.param(None, id="null"), pytest.param([], id="empty_list")])
    async def test_null_or_empty_list_gives_no_source_and_an_entry_without_sources_changes_nothing(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
        no_source: list[Any] | None,
    ) -> None:
        branch = default_branch_scope_class
        given = [{"id": groups["dc-emea"]}]
        profile_id = await create(
            db=db,
            branch=branch,
            query=CREATE_PROFILE,
            kind=ROUTER_PROFILE,
            session=session_admin_scope_class,
            name=f"profile-clears-{'null' if no_source is None else 'empty'}",
            metadata={
                "target_sources": given,
                "target_field_sources": [
                    {"field": "description", "sources": given},
                    {"field": "tags", "sources": given},
                ],
            },
        )

        await run(
            db=db,
            branch=branch,
            query=UPDATE_PROFILE,
            session=session_admin_scope_class,
            variables={
                "id": profile_id,
                "metadata": {
                    "target_sources": no_source,
                    "target_field_sources": [{"field": "description", "sources": no_source}, {"field": "tags"}],
                },
            },
        )

        assert await read_given_sources(db, branch, ROUTER_PROFILE, profile_id, fields=["description", "tags"]) == {
            "sources": [],
            "target_sources": [],
            "target_field_sources": field_sources(("description", []), ("tags", [groups["dc-emea"]])),
        }

    async def test_node_that_is_not_a_profile_or_a_template_gives_no_source(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        router_id = await create(
            db=db,
            branch=branch,
            query=CREATE_ROUTER,
            kind=ROUTER,
            session=session_admin_scope_class,
            name="router-gives-nothing",
        )

        assert await read_given_sources(db, branch, ROUTER, router_id, fields=None) == {
            "sources": [],
            "target_sources": [],
            "target_field_sources": None,
        }

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_GIVEN_SOURCES_TEST_CASES])
    async def test_given_sources_refuse_the_mutation(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
        test_case: RefusedGivenSourcesTestCase,
    ) -> None:
        message = await run_refused(
            db=db,
            branch=default_branch_scope_class,
            session=session_admin_scope_class,
            query=test_case.query,
            variables={"name": f"refused-{test_case.name}", "metadata": test_case.node_metadata},
        )

        assert message == test_case.expected_message

    @pytest.mark.parametrize(
        ("giver", "query"),
        [
            pytest.param("profile", CREATE_PROFILE, id="profile"),
            pytest.param("template", CREATE_TEMPLATE, id="template"),
        ],
    )
    @pytest.mark.parametrize("field", [pytest.param(None, id="node"), pytest.param("description", id="attribute")])
    async def test_given_sources_refuse_a_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
        giver: str,
        query: str,
        field: str | None,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        holder = field or "node"
        profile_id = await create(
            db=db,
            branch=branch,
            query=CREATE_PROFILE,
            kind=ROUTER_PROFILE,
            session=session,
            name=f"given-{giver}-{holder}",
        )
        if field is None:
            metadata, path = {"target_sources": [{"id": profile_id}]}, "node_metadata.target_sources"
        else:
            metadata = {"target_field_sources": [{"field": field, "sources": [{"id": profile_id}]}]}
            path = "node_metadata.target_field_sources.sources"

        message = await run_refused(
            db=db,
            branch=branch,
            session=session,
            query=query,
            variables={"name": f"no-profile-{giver}-{holder}", "metadata": metadata},
        )

        assert message == (
            "Only an account, an account group, a repository, a resource pool or an object template can be a source,"
            f" not: {profile_id} at {path}"
        )

    async def test_target_field_sources_refuses_a_name_that_is_not_a_field_of_the_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        groups: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch = default_branch_scope_class
        profile_id = await create(
            db=db,
            branch=branch,
            query=CREATE_PROFILE,
            kind=ROUTER_PROFILE,
            session=session_admin_scope_class,
            name="profile-read-unknown",
        )

        message = await run_refused(
            db=db,
            branch=branch,
            session=session_admin_scope_class,
            query=READ_GIVEN_SOURCES % {"kind": ROUTER_PROFILE},
            variables={"ids": [profile_id], "fields": ["unknown"]},
        )

        assert message == "unknown is not an attribute or a relationship of TestRouter at target_field_sources.fields"
