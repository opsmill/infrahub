from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.profiles.gather import gather_trigger_profile_refresh
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.graphql import graphql, graphql_query
from tests.helpers.ownership import add_node, create, create_groups, run
from tests.helpers.permissions import define_permissions
from tests.helpers.schema.ownership import ROUTER_SCHEMA

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ROUTER, ROUTER_PROFILE = "TestRouter", "ProfileTestRouter"

CREATE_PROFILE = """
mutation($name: String!, $priority: BigInt, $description: String, $tags: [RelatedNodeInput], $metadata: NodeMetadataInput) {
    ProfileTestRouterCreate(
        data: {
            profile_name: {value: $name}
            profile_priority: {value: $priority}
            description: {value: $description}
            tags: {peers: $tags}
            node_metadata: $metadata
        }
    ) { object { id } }
}
"""

UPDATE_PROFILE = """
mutation($id: String!, $metadata: NodeMetadataInput) {
    ProfileTestRouterUpdate(data: {id: $id, node_metadata: $metadata}) { ok }
}
"""

CREATE_ROUTER = """
mutation($name: String!, $profiles: [RelatedNodeInput], $metadata: NodeMetadataInput, $description: TextAttributeCreate) {
    TestRouterCreate(
        data: {
            name: {value: $name}
            profiles: {peers: $profiles}
            node_metadata: $metadata
            description: $description
        }
    ) { object { id } }
}
"""

CREATE_TEMPLATE = """
mutation($name: String!, $tags: [RelatedNodeInput], $metadata: NodeMetadataInput) {
    TemplateTestRouterCreate(data: {template_name: {value: $name}, tags: {peers: $tags}, node_metadata: $metadata}) {
        object { id }
    }
}
"""

CREATE_ROUTER_FROM_TEMPLATE = """
mutation($name: String!, $template: String!%(tags_variable)s) {
    TestRouterCreate(data: {name: {value: $name}, object_template: {peer: {id: $template}}%(tags_field)s}) {
        object { id }
    }
}
"""
# Peers given in the payload count as set by the user, so the template would not copy its peers.
TAGS_INPUT = {"tags_variable": ", $tags: [RelatedNodeInput]", "tags_field": ", tags: {peers: $tags}"}
NO_TAGS_INPUT = {"tags_variable": "", "tags_field": ""}

UPDATE_ROUTER = """
mutation($data: TestRouterUpdateInput!) {
    TestRouterUpdate(data: $data) { ok }
}
"""

UPSERT_ROUTER_WITH_PROFILE = """
mutation($name: String!, $profile: String!) {
    TestRouterUpsert(data: {name: {value: $name}, profiles: {peers: [{hfid: [$profile]}]}}) { ok }
}
"""

CHANGE_RELATIONSHIP = """
mutation($id: String!, $name: String!, $nodes: [RelatedNodeInput]) {
    %(mutation)s(data: {id: $id, name: $name, nodes: $nodes}) { ok }
}
"""

READ_ROUTER = """
query($ids: [ID]) {
    TestRouter(ids: $ids) {
        edges {
            node_metadata { sources { id } }
            node {
                description { value sources { id } }
                tags { sources { id } edges { node { id } properties { source { id } } } }
            }
        }
    }
}
"""


SOURCES_NEXT_TO_THE_PROFILE = (
    "The sources of description hold a profile, so they must be the sources that the profile which sets its value"
    " gives. Leave the profile out to set other sources at description.sources"
)
RELATIONSHIP_SOURCES_NEXT_TO_THE_PROFILE = (
    "The sources of tags hold a profile, so they must be the sources that the profile which sets its peers gives."
    " Leave the profile out to set other sources at tags.sources"
)
NODE_SOURCES_NEXT_TO_THE_PROFILE = (
    "The sources of the node hold a profile, so they must be the sources that the profile gives to the node. Leave"
    " the profile out to set other sources at node_metadata.sources"
)


async def run_refused(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, query: str, variables: dict[str, Any]
) -> str:
    service = await InfrahubServices.new(workflow=WorkflowLocalExecution())
    result = await graphql_query(
        query=query, db=db, branch=branch, variables=variables, service=service, account_session=session
    )
    assert result.errors
    return result.errors[0].message


def ids(*node_ids: str) -> list[dict[str, str]]:
    return [{"id": node_id} for node_id in sorted(node_ids)]


def field_sources(*fields: tuple[str, list[str]]) -> list[dict[str, Any]]:
    return [{"field": name, "sources": [{"id": source_id} for source_id in source_ids]} for name, source_ids in fields]


async def read_router(db: InfrahubDatabase, branch: Branch, router_id: str) -> dict[str, Any]:
    data = await run(db=db, branch=branch, query=READ_ROUTER, variables={"ids": [router_id]})
    edges = data[ROUTER]["edges"]
    assert len(edges) == 1
    node = edges[0]["node"]
    return {
        "sources": [source["id"] for source in edges[0]["node_metadata"]["sources"]],
        "description": node["description"]["value"],
        "description_sources": [source["id"] for source in node["description"]["sources"]],
        "tags_sources": [source["id"] for source in node["tags"]["sources"]],
        "tag_link_sources": sorted(
            (edge["properties"]["source"] or {}).get("id") or "" for edge in node["tags"]["edges"]
        ),
    }


class TestProfileSources:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        registry.schema.register_schema(schema=ROUTER_SCHEMA, branch=default_branch_scope_class.name)
        default_branch_scope_class.update_schema_hash()
        groups = await create_groups(db=db)
        tags = {name: (await add_node(db=db, kind=InfrahubKind.TAG, name=name)).id for name in ("blue", "red")}
        sync = await add_node(db=db, kind=InfrahubKind.ACCOUNT, name="cmdb-sync", password="a-password")
        repository = await add_node(
            db=db, kind=InfrahubKind.REPOSITORY, name="infra-data", location="git@example.com:infra-data.git"
        )
        return {**groups, **tags, "cmdb-sync": sync.id, "infra-data": repository.id}

    async def create_profile(
        self, db: InfrahubDatabase, branch: Branch, session: AccountSession, name: str, **variables: Any
    ) -> str:
        return await create(
            db=db, branch=branch, query=CREATE_PROFILE, kind=ROUTER_PROFILE, session=session, name=name, **variables
        )

    async def create_router(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        session: AccountSession,
        name: str,
        *profile_ids: str,
        **variables: Any,
    ) -> str:
        return await create(
            db=db,
            branch=branch,
            query=CREATE_ROUTER,
            kind=ROUTER,
            session=session,
            name=name,
            profiles=[{"id": profile_id} for profile_id in profile_ids],
            **variables,
        )

    async def update_router(
        self, db: InfrahubDatabase, branch: Branch, session: AccountSession, router_id: str, **data: Any
    ) -> None:
        await run(
            db=db, branch=branch, query=UPDATE_ROUTER, session=session, variables={"data": {"id": router_id, **data}}
        )

    async def test_attribute_takes_the_given_sources_then_the_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "attribute-sources",
            description="from profile",
            metadata={
                "target_field_sources": [
                    {"field": "description", "sources": [{"id": dataset["dc-emea"]}, {"id": dataset["security"]}]}
                ]
            },
        )
        router_id = await self.create_router(db, branch, session, "router-attribute-sources", profile_id)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == "from profile"
        assert sorted(router["description_sources"]) == sorted([dataset["dc-emea"], dataset["security"], profile_id])

        # A later write of the node gives the sources that the profile gives at that time.
        await run(
            db=db,
            branch=branch,
            query=UPDATE_PROFILE,
            session=session,
            variables={
                "id": profile_id,
                "metadata": {
                    "target_field_sources": [{"field": "description", "sources": [{"id": dataset["network-emea"]}]}]
                },
            },
        )
        await self.update_router(db, branch, session, router_id, name={"value": "router-attribute-sources-2"})
        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["description_sources"]) == sorted([dataset["network-emea"], profile_id])

        await run(
            db=db,
            branch=branch,
            query=UPDATE_PROFILE,
            session=session,
            variables={
                "id": profile_id,
                "metadata": {"target_field_sources": [{"field": "description", "sources": []}]},
            },
        )
        await self.update_router(db, branch, session, router_id, name={"value": "router-attribute-sources-3"})
        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description_sources"] == [profile_id]

    async def test_attribute_without_given_sources_takes_the_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(db, branch, session, "attribute-no-sources", description="plain")
        router_id = await self.create_router(db, branch, session, "router-attribute-no-sources", profile_id)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description_sources"] == [profile_id]
        assert router["sources"] == []

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param({"description": {"value": "set by hand"}}, id="value_changed_by_hand"),
            pytest.param({"profiles": {"peers": []}}, id="profile_removed"),
        ],
    )
    async def test_attribute_loses_the_sources_with_the_value_of_the_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        change: dict[str, Any],
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        name = "router-loses-" + next(iter(change))
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"loses-{next(iter(change))}",
            description="from profile",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, name, profile_id)

        await self.update_router(db, branch, session, router_id, **change)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description_sources"] == []

    async def test_relationship_takes_the_list_only_when_the_profile_gives_sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        giving_id = await self.create_profile(
            db,
            branch,
            session,
            "relationship-sources",
            tags=[{"id": dataset["blue"]}],
            metadata={"target_field_sources": [{"field": "tags", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        plain_id = await self.create_profile(
            db, branch, session, "relationship-no-sources", tags=[{"id": dataset["blue"]}]
        )
        giving_router = await self.create_router(db, branch, session, "router-relationship-sources", giving_id)
        plain_router = await self.create_router(db, branch, session, "router-relationship-no-sources", plain_id)

        router = await read_router(db=db, branch=branch, router_id=giving_router)
        assert sorted(router["tags_sources"]) == sorted([dataset["dc-emea"], giving_id])
        assert router["tag_link_sources"] == [giving_id]
        router = await read_router(db=db, branch=branch, router_id=plain_router)
        assert router["tags_sources"] == []
        assert router["tag_link_sources"] == [plain_id]

        # The user takes the peers over, so the list that the profile gave goes away.
        await self.update_router(db, branch, session, giving_router, tags={"peers": [{"id": dataset["red"]}]})
        router = await read_router(db=db, branch=branch, router_id=giving_router)
        assert router["tags_sources"] == []
        assert router["tag_link_sources"] == [""]

    async def test_node_takes_the_given_sources_unless_the_user_set_its_own(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db, branch, session, "node-sources", metadata={"target_sources": [{"id": dataset["dc-emea"]}]}
        )
        given_router = await self.create_router(db, branch, session, "router-node-sources", profile_id)
        own_router = await self.create_router(
            db,
            branch,
            session,
            "router-own-node-sources",
            profile_id,
            metadata={"sources": [{"id": dataset["security"]}]},
        )

        assert sorted((await read_router(db, branch, given_router))["sources"]) == sorted(
            [dataset["dc-emea"], profile_id]
        )
        assert (await read_router(db, branch, own_router))["sources"] == [dataset["security"]]

        # A later write applies the profile again, and the list that the user set stays.
        await self.update_router(db, branch, session, own_router, name={"value": "router-own-node-sources-2"})
        assert (await read_router(db, branch, own_router))["sources"] == [dataset["security"]]

        await self.update_router(db, branch, session, given_router, profiles={"peers": []})
        await self.update_router(db, branch, session, own_router, profiles={"peers": []})

        assert (await read_router(db, branch, given_router))["sources"] == []
        assert (await read_router(db, branch, own_router))["sources"] == [dataset["security"]]

    async def test_profile_that_wins_the_value_gives_the_sources(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        first_id = await self.create_profile(
            db,
            branch,
            session,
            "wins-the-value",
            priority=1,
            description="first",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        second_id = await self.create_profile(
            db,
            branch,
            session,
            "loses-the-value",
            priority=2,
            description="second",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["security"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, "router-two-profiles", second_id, first_id)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == "first"
        assert sorted(router["description_sources"]) == sorted([dataset["dc-emea"], first_id])

    async def test_relationship_mutations_give_and_clear_the_sources_of_the_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "relationship-mutations",
            tags=[{"id": dataset["blue"]}],
            metadata={
                "target_sources": [{"id": dataset["dc-emea"]}],
                "target_field_sources": [{"field": "tags", "sources": [{"id": dataset["security"]}]}],
            },
        )
        router_id = await self.create_router(db, branch, session, "router-relationship-mutations")

        async def change(mutation: str, name: str, peer_id: str) -> dict[str, Any]:
            await run(
                db=db,
                branch=branch,
                query=CHANGE_RELATIONSHIP % {"mutation": mutation},
                variables={"id": router_id, "name": name, "nodes": [{"id": peer_id}]},
            )
            return await read_router(db=db, branch=branch, router_id=router_id)

        router = await change(mutation="RelationshipAdd", name="profiles", peer_id=profile_id)
        assert sorted(router["sources"]) == sorted([dataset["dc-emea"], profile_id])
        assert sorted(router["tags_sources"]) == sorted([dataset["security"], profile_id])

        # A peer that the user adds takes the relationship over from the profile.
        router = await change(mutation="RelationshipAdd", name="tags", peer_id=dataset["red"])
        assert router["tags_sources"] == []

        router = await change(mutation="RelationshipRemove", name="profiles", peer_id=profile_id)
        assert router["sources"] == []

    async def test_relationship_remove_of_every_peer_of_the_profile_clears_its_list(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "remove-every-peer",
            tags=[{"id": dataset["blue"]}],
            metadata={"target_field_sources": [{"field": "tags", "sources": [{"id": dataset["security"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, "router-remove-every-peer", profile_id)
        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["tags_sources"]) == sorted([dataset["security"], profile_id])

        await run(
            db=db,
            branch=branch,
            query=CHANGE_RELATIONSHIP % {"mutation": "RelationshipRemove"},
            variables={"id": router_id, "name": "tags", "nodes": [{"id": dataset["blue"]}]},
        )
        await run(
            db=db,
            branch=branch,
            query=CHANGE_RELATIONSHIP % {"mutation": "RelationshipAdd"},
            variables={"id": router_id, "name": "tags", "nodes": [{"id": dataset["red"]}]},
        )

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["tag_link_sources"] == [""]
        assert router["tags_sources"] == []

    async def test_node_sources_that_the_user_clears_stay_cleared(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db, branch, session, "cleared-node-sources", metadata={"target_sources": ids(dataset["cmdb-sync"])}
        )
        router_id = await self.create_router(db, branch, session, "router-cleared-node-sources", profile_id)
        assert sorted((await read_router(db, branch, router_id))["sources"]) == sorted(
            [dataset["cmdb-sync"], profile_id]
        )

        await self.update_router(db, branch, session, router_id, node_metadata={"sources": []})
        assert (await read_router(db, branch, router_id))["sources"] == []

        await self.update_router(db, branch, session, router_id, name={"value": "router-cleared-node-sources-2"})
        assert (await read_router(db, branch, router_id))["sources"] == []

    @pytest.mark.parametrize("resend", ["update", "relationship_add", "upsert_by_hfid"])
    async def test_node_sources_that_the_user_clears_stay_cleared_when_the_same_profiles_are_sent(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        resend: str,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db, branch, session, f"resent-profile-{resend}", metadata={"target_sources": ids(dataset["cmdb-sync"])}
        )
        router_id = await self.create_router(db, branch, session, f"router-resent-profile-{resend}", profile_id)
        await self.update_router(db, branch, session, router_id, node_metadata={"sources": []})
        assert (await read_router(db, branch, router_id))["sources"] == []

        if resend == "update":
            await self.update_router(db, branch, session, router_id, profiles={"peers": [{"id": profile_id}]})
        elif resend == "upsert_by_hfid":
            await run(
                db=db,
                branch=branch,
                query=UPSERT_ROUTER_WITH_PROFILE,
                variables={"name": f"router-resent-profile-{resend}", "profile": f"resent-profile-{resend}"},
            )
        else:
            await run(
                db=db,
                branch=branch,
                query=CHANGE_RELATIONSHIP % {"mutation": "RelationshipAdd"},
                variables={"id": router_id, "name": "profiles", "nodes": [{"id": profile_id}]},
            )

        assert (await read_router(db, branch, router_id))["sources"] == []

    @pytest.mark.parametrize(
        ("mutation", "profile_tags"), [("RelationshipAdd", ["blue"]), ("RelationshipRemove", ["blue", "red"])]
    )
    async def test_relationship_change_records_the_clear_of_the_profile_list_in_its_event(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        create_test_admin_scope_class: Node,
        default_permission_backend_scope_class: None,
        mutation: str,
        profile_tags: list[str],
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        await define_permissions(
            account=create_test_admin_scope_class,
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
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"clear-{mutation}",
            tags=[{"id": dataset[tag]} for tag in profile_tags],
            metadata={"target_field_sources": [{"field": "tags", "sources": [{"id": dataset["security"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, f"router-clear-in-event-{mutation}", profile_id)
        assert sorted((await read_router(db, branch, router_id))["tags_sources"]) == sorted(
            [dataset["security"], profile_id]
        )
        events = MemoryInfrahubEvent()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=branch,
            account_session=session,
            service=await InfrahubServices.new(workflow=WorkflowRecorder(), event=events),
        )

        result = await graphql(
            schema=gql_params.schema,
            source=CHANGE_RELATIONSHIP % {"mutation": mutation},
            context_value=gql_params.context,
            root_value=None,
            variable_values={"id": router_id, "name": "tags", "nodes": [{"id": dataset["red"]}]},
        )
        assert gql_params.context.background
        await gql_params.context.background()

        assert result.errors is None
        assert (await read_router(db, branch, router_id))["tags_sources"] == []
        recorded = [
            name
            for event in events.events
            if isinstance(event, NodeUpdatedEvent) and event.node_id == router_id
            for name in event.changelog.attributes
            if name.endswith("__sources")
        ]
        router_events = [
            event for event in events.events if isinstance(event, NodeUpdatedEvent) and event.node_id == router_id
        ]
        assert [sorted(event.changelog.relationships) for event in router_events] == [["tags"]]
        assert recorded == ["tags__sources"]

    @pytest.mark.parametrize(
        ("name", "sent", "refused"),
        [
            pytest.param("next-to-another", ["profile", "network-emea"], True, id="profile_next_to_another_source"),
            pytest.param("profile-only", ["profile"], True, id="profile_without_its_given_sources"),
            pytest.param("list-of-profile", ["dc-emea", "profile"], False, id="list_of_the_profile"),
        ],
    )
    async def test_attribute_sources_that_hold_the_profile_must_be_its_list(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        name: str,
        sent: list[str],
        refused: bool,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"holds-{name}",
            description="from profile",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, f"router-holds-{name}", profile_id)
        sources = [{"id": profile_id if key == "profile" else dataset[key]} for key in sent]
        variables = {"data": {"id": router_id, "description": {"sources": sources}}}

        if refused:
            message = await run_refused(db=db, branch=branch, session=session, query=UPDATE_ROUTER, variables=variables)
            assert message == SOURCES_NEXT_TO_THE_PROFILE
        else:
            await run(db=db, branch=branch, query=UPDATE_ROUTER, session=session, variables=variables)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == "from profile"
        assert sorted(router["description_sources"]) == sorted([dataset["dc-emea"], profile_id])

    @pytest.mark.parametrize(
        ("name", "sent", "refused"),
        [
            pytest.param(
                "tags-next-to-another", ["profile", "network-emea"], True, id="profile_next_to_another_source"
            ),
            pytest.param("tags-profile-only", ["profile"], True, id="profile_without_its_given_sources"),
            pytest.param("tags-list-of-profile", ["dc-emea", "profile"], False, id="list_of_the_profile"),
        ],
    )
    async def test_relationship_sources_that_hold_the_profile_must_be_its_list(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        name: str,
        sent: list[str],
        refused: bool,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"holds-{name}",
            tags=[{"id": dataset["blue"]}],
            metadata={"target_field_sources": [{"field": "tags", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, f"router-holds-{name}", profile_id)
        sources = [{"id": profile_id if key == "profile" else dataset[key]} for key in sent]
        variables = {"data": {"id": router_id, "tags": {"sources": sources}}}

        if refused:
            message = await run_refused(db=db, branch=branch, session=session, query=UPDATE_ROUTER, variables=variables)
            assert message == RELATIONSHIP_SOURCES_NEXT_TO_THE_PROFILE
        else:
            await run(db=db, branch=branch, query=UPDATE_ROUTER, session=session, variables=variables)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["tags_sources"]) == sorted([dataset["dc-emea"], profile_id])

    @pytest.mark.parametrize(
        ("name", "sent", "refused"),
        [
            pytest.param("node-next-to-another", ["profile", "infra-data"], True, id="profile_next_to_another_source"),
            pytest.param("node-profile-only", ["profile"], True, id="profile_without_its_given_sources"),
            pytest.param("node-list-of-profile", ["cmdb-sync", "profile"], False, id="list_of_the_profile"),
        ],
    )
    async def test_node_sources_that_hold_the_profile_must_be_its_list(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        name: str,
        sent: list[str],
        refused: bool,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db, branch, session, f"holds-{name}", metadata={"target_sources": ids(dataset["cmdb-sync"])}
        )
        router_id = await self.create_router(db, branch, session, f"router-holds-{name}", profile_id)
        sources = [{"id": profile_id if key == "profile" else dataset[key]} for key in sent]
        variables = {"data": {"id": router_id, "node_metadata": {"sources": sources}}}

        if refused:
            message = await run_refused(db=db, branch=branch, session=session, query=UPDATE_ROUTER, variables=variables)
            assert message == NODE_SOURCES_NEXT_TO_THE_PROFILE
        else:
            await run(db=db, branch=branch, query=UPDATE_ROUTER, session=session, variables=variables)
        await self.update_router(db, branch, session, router_id, name={"value": f"router-holds-{name}-2"})

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["sources"]) == sorted([dataset["cmdb-sync"], profile_id])

    async def test_attribute_sources_without_the_profile_take_the_value_over(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "taken-over",
            description="from profile",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        router_id = await self.create_router(db, branch, session, "router-taken-over", profile_id)

        await self.update_router(db, branch, session, router_id, description={"sources": [{"id": dataset["security"]}]})
        await self.update_router(db, branch, session, router_id, name={"value": "router-taken-over-2"})

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == "from profile"
        assert router["description_sources"] == [dataset["security"]]

    async def test_create_refuses_sources_next_to_the_profile(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "create-refused",
            description="from profile",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )

        message = await run_refused(
            db=db,
            branch=branch,
            session=session,
            query=CREATE_ROUTER,
            variables={
                "name": "router-create-refused",
                "profiles": [{"id": profile_id}],
                "description": {"sources": [{"id": profile_id}, {"id": dataset["security"]}]},
            },
        )

        assert message == SOURCES_NEXT_TO_THE_PROFILE

    @pytest.mark.parametrize(
        ("name", "has_profile", "description"),
        [
            pytest.param("with-value", True, {"value": "mine"}, id="user_value_next_to_the_list_of_the_profile"),
            pytest.param("without-profile", False, {}, id="node_without_the_profile"),
        ],
    )
    async def test_update_refuses_a_profile_that_does_not_set_the_value(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        name: str,
        has_profile: bool,
        description: dict[str, Any],
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"not-setting-{name}",
            description="from profile",
            metadata={"target_field_sources": [{"field": "description", "sources": [{"id": dataset["dc-emea"]}]}]},
        )
        router_id = await self.create_router(
            db, branch, session, f"router-not-setting-{name}", *([profile_id] if has_profile else [])
        )

        message = await run_refused(
            db=db,
            branch=branch,
            session=session,
            query=UPDATE_ROUTER,
            variables={
                "data": {
                    "id": router_id,
                    "description": {**description, "sources": [{"id": dataset["dc-emea"]}, {"id": profile_id}]},
                }
            },
        )

        assert message == SOURCES_NEXT_TO_THE_PROFILE
        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == ("from profile" if has_profile else None)

    @pytest.mark.parametrize(
        ("name", "given", "user_tags", "expected"),
        [
            pytest.param(
                "given", True, None, ["dc-emea", "template"], id="template_gives_sources_to_the_peers_it_copies"
            ),
            pytest.param("not-given", False, None, [], id="template_without_given_sources"),
            pytest.param("user-peers", True, ["red"], [], id="peers_that_the_create_sets"),
        ],
    )
    async def test_template_gives_its_sources_to_the_relationships_it_copies(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        name: str,
        given: bool,
        user_tags: list[str] | None,
        expected: list[str],
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        metadata = {"target_field_sources": [{"field": "tags", "sources": [{"id": dataset["dc-emea"]}]}]}
        template_id = await create(
            db=db,
            branch=branch,
            query=CREATE_TEMPLATE,
            kind="TemplateTestRouter",
            session=session,
            name=f"template-{name}",
            tags=[{"id": dataset["blue"]}],
            metadata=metadata if given else None,
        )
        router_id = await create(
            db=db,
            branch=branch,
            query=CREATE_ROUTER_FROM_TEMPLATE % (TAGS_INPUT if user_tags else NO_TAGS_INPUT),
            kind=ROUTER,
            session=session,
            name=f"router-template-{name}",
            template=template_id,
            **({"tags": [{"id": dataset[tag]} for tag in user_tags]} if user_tags else {}),
        )

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["tags_sources"]) == sorted(
            template_id if key == "template" else dataset[key] for key in expected
        )

    async def test_device_holds_the_sources_of_its_profile_until_the_profile_goes_away(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            "synced-description",
            description="managed by sync",
            metadata={
                "target_field_sources": field_sources(("description", [dataset["cmdb-sync"], dataset["infra-data"]]))
            },
        )
        router_id = await self.create_router(db, branch, session, "router-synced-description", profile_id)

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] == "managed by sync"
        assert sorted(router["description_sources"]) == sorted(
            [dataset["cmdb-sync"], dataset["infra-data"], profile_id]
        )

        await self.update_router(db, branch, session, router_id, profiles={"peers": []})

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert router["description"] is None
        assert router["description_sources"] == []

    async def test_device_created_from_a_template_holds_its_sources_and_the_template(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        template_id = await create(
            db=db,
            branch=branch,
            query=CREATE_TEMPLATE,
            kind="TemplateTestRouter",
            session=session,
            name="template-synced",
            metadata={"target_sources": ids(dataset["cmdb-sync"])},
        )
        router_id = await create(
            db=db,
            branch=branch,
            query=CREATE_ROUTER_FROM_TEMPLATE % NO_TAGS_INPUT,
            kind=ROUTER,
            session=session,
            name="router-from-template-synced",
            template=template_id,
        )

        router = await read_router(db=db, branch=branch, router_id=router_id)
        assert sorted(router["sources"]) == sorted([dataset["cmdb-sync"], template_id])

    @pytest.mark.parametrize(
        ("metadata", "field_name"),
        [
            pytest.param({"target_sources": ["dc-emea"]}, "node_metadata__target_sources", id="node"),
            pytest.param(
                {"target_field_sources": [("description", ["dc-emea"])]}, "description__target_sources", id="attribute"
            ),
            pytest.param({"target_field_sources": [("tags", ["dc-emea"])]}, "tags__target_sources", id="relationship"),
        ],
    )
    async def test_change_of_the_given_sources_matches_the_refresh_trigger(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: dict[str, str],
        session_admin_scope_class: AccountSession,
        metadata: dict[str, Any],
        field_name: str,
    ) -> None:
        branch, session = default_branch_scope_class, session_admin_scope_class
        profile_id = await self.create_profile(
            db,
            branch,
            session,
            f"trigger-{field_name.partition('__')[0]}",
            description="from profile",
            tags=[{"id": dataset["blue"]}],
        )
        if "target_sources" in metadata:
            variables = {"target_sources": ids(*(dataset[key] for key in metadata["target_sources"]))}
        else:
            variables = {
                "target_field_sources": field_sources(
                    *((name, [dataset[key] for key in keys]) for name, keys in metadata["target_field_sources"])
                )
            }
        events = MemoryInfrahubEvent()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=branch,
            account_session=session,
            service=await InfrahubServices.new(workflow=WorkflowRecorder(), event=events),
        )

        result = await graphql(
            schema=gql_params.schema,
            source=UPDATE_PROFILE,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"id": profile_id, "metadata": variables},
        )
        assert gql_params.context.background
        await gql_params.context.background()

        assert result.errors is None
        trigger = next(
            trigger for trigger in await gather_trigger_profile_refresh() if trigger.profile_kind == ROUTER_PROFILE
        )
        match = trigger.trigger.match_related
        assert isinstance(match, dict)
        matched = [
            related["infrahub.field.name"]
            for event in events.events
            if isinstance(event, NodeUpdatedEvent) and event.node_id == profile_id
            for related in event.get_related()
            if related.get("prefect.resource.role") in match["prefect.resource.role"]
            and related.get("infrahub.field.name") in match["infrahub.field.name"]
        ]
        assert matched == [field_name]
