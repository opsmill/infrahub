from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.create import create_node
from infrahub.core.ownership.models import NODE_TARGET_HOLDER, HolderKey
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.events import send_events
from tests.helpers.graphql import graphql
from tests.helpers.ownership import add_node
from tests.helpers.ownership import set_owners as write_owners
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA, ROUTER_SCHEMA

if TYPE_CHECKING:
    from prefect.client.orchestration import PrefectClient

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent

SET_OWNERS = """
mutation($id: String!, $owners: [MetadataNodeInput!]) {
    TestTenantUpdate(data: {id: $id, node_metadata: {owners: $owners}}) { ok }
}
"""

QUERY_CHANGES = """
query($ids: [String!]) {
    InfrahubEvent(primary_node__ids: $ids) {
        edges {
            node {
                id
                ... on NodeMutatedEvent {
                    payload
                    attributes { action kind name value value_previous }
                }
            }
        }
    }
}
"""

SET_NAME_OWNERS = """
mutation($id: String!, $owners: [MetadataNodeInput!]) {
    TestTenantUpdate(data: {id: $id, name: {owners: $owners}}) { ok }
}
"""

SET_SOURCES = """
mutation($id: String!, $sources: [MetadataNodeInput!]) {
    TestTenantUpdate(data: {id: $id, node_metadata: {sources: $sources}}) { ok }
}
"""

SET_NAME_SOURCES = """
mutation($id: String!, $sources: [MetadataNodeInput!]) {
    TestTenantUpdate(data: {id: $id, name: {sources: $sources}}) { ok }
}
"""

SET_TARGET_SOURCES = """
mutation($id: String!, $sources: [MetadataNodeInput!]) {
    ProfileTestTenantUpdate(data: {id: $id, node_metadata: {target_sources: $sources}}) { ok }
}
"""

SET_ROUTER_OWNERS = """
mutation($id: String!, $owners: [MetadataNodeInput!]) {
    TestRouterUpdate(
        data: {id: $id, node_metadata: {owners: $owners, field_owners: [{field: "tags", owners: $owners}]}}
    ) { ok }
}
"""

QUERY_BRANCH_CHANGES = """
query($ids: [String!], $branches: [String!]) {
    InfrahubEvent(primary_node__ids: $ids, branches: $branches) {
        edges { node { id ... on NodeMutatedEvent { attributes { name value } } } }
    }
}
"""


async def set_owners(
    db: InfrahubDatabase,
    branch: Branch,
    session: AccountSession,
    node_id: str,
    owner_ids: list[str],
    mutation: str = SET_OWNERS,
    variables: dict[str, Any] | None = None,
) -> list[InfrahubEvent]:
    """Change the owners of a tenant through its update mutation, and return the events that the mutation sends."""
    event_service = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=event_service, workflow=WorkflowLocalExecution())
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=session)
    result = await graphql(
        schema=gql_params.schema,
        source=mutation,
        context_value=gql_params.context,
        variable_values={"id": node_id, "owners": [{"id": owner_id} for owner_id in owner_ids], **(variables or {})},
    )
    assert result.errors is None, result.errors
    assert gql_params.context.background
    await gql_params.context.background()
    return event_service.events


async def read_changes(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, node_id: str
) -> dict[str, dict[str, Any]]:
    """Return the activity log entries of a node, by event ID."""
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session)
    result = await graphql(
        schema=gql_params.schema,
        source=QUERY_CHANGES,
        context_value=gql_params.context,
        variable_values={"ids": [node_id]},
    )
    assert result.errors is None, result.errors
    assert result.data
    return {edge["node"]["id"]: edge["node"] for edge in result.data["InfrahubEvent"]["edges"]}


class TestActivityLogOfOwnersAndSources:
    """The tests share one database, so each test creates its own tenant and account groups under unique names."""

    @pytest.fixture(scope="class")
    async def main_branch(
        self, default_branch_scope_class: Branch, register_core_models_schema_scope_class: SchemaBranch
    ) -> Branch:
        registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=default_branch_scope_class.name)
        registry.schema.register_schema(schema=ROUTER_SCHEMA, branch=default_branch_scope_class.name)
        default_branch_scope_class.update_schema_hash()
        return default_branch_scope_class

    async def test_activity_log_shows_the_display_labels_that_the_owners_have_when_the_log_is_read(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        emea = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-emea")
        network = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-emea")
        tenant = await add_node(db=db, kind="TestTenant", name="tenant-node-owners")
        # The changelog lists the owner IDs in this order, and the log keeps it.
        first, second = sorted([emea, network], key=lambda group: group.id)

        set_events = await set_owners(
            db=db,
            branch=main_branch,
            session=session_admin_scope_class,
            node_id=tenant.id,
            owner_ids=[emea.id, network.id],
        )
        removed_events = await set_owners(
            db=db, branch=main_branch, session=session_admin_scope_class, node_id=tenant.id, owner_ids=[]
        )
        await send_events(client=prefect_client, events=set_events + removed_events)
        set_id, removed_id = str(set_events[0].meta.id), str(removed_events[0].meta.id)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=tenant.id)

        labels = f"{first.name.value}, {second.name.value}"
        assert {event_id: change["attributes"] for event_id, change in changes.items()} == {
            set_id: [
                {
                    "action": "ADDED",
                    "kind": "List",
                    "name": "node_metadata__owners",
                    "value": labels,
                    "value_previous": None,
                }
            ],
            removed_id: [
                {
                    "action": "UPDATED",
                    "kind": "List",
                    "name": "node_metadata__owners",
                    "value": "",
                    "value_previous": labels,
                }
            ],
        }
        stored = changes[set_id]["payload"]["data"]["changelog"]["attributes"]["node_metadata__owners"]
        assert (stored["value"], stored["value_previous"]) == (f'["{first.id}","{second.id}"]', None)

        group = await NodeManager.get_one(db=db, id=emea.id, raise_on_error=True)
        group.name.value = "dc-europe"
        await group.save(db=db)
        await network.delete(db=db)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=tenant.id)

        renamed = {emea.id: "dc-europe", network.id: "deleted owner"}
        labels = f"{renamed[first.id]}, {renamed[second.id]}"
        assert changes[set_id]["attributes"][0]["value"] == labels
        assert changes[removed_id]["attributes"][0]["value_previous"] == labels
        stored = changes[set_id]["payload"]["data"]["changelog"]["attributes"]["node_metadata__owners"]
        assert stored["value"] == f'["{first.id}","{second.id}"]'

    async def test_activity_log_shows_the_labels_of_the_single_owner_and_of_the_owners_of_an_attribute(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        apac = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-apac")
        network = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-apac")
        tenant = await add_node(db=db, kind="TestTenant", name="tenant-attribute-owners")
        first, second = sorted([apac, network], key=lambda group: group.id)

        events = []
        for owners in ([apac], [network], [apac, network]):
            events += await set_owners(
                db=db,
                branch=main_branch,
                session=session_admin_scope_class,
                node_id=tenant.id,
                owner_ids=[owner.id for owner in owners],
                mutation=SET_NAME_OWNERS,
            )
        await send_events(client=prefect_client, events=events)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=tenant.id)

        added, updated, listed = (changes[str(event.meta.id)] for event in events)
        assert added["attributes"][1:] == [
            {"action": "ADDED", "kind": "List", "name": "name__owners", "value": "dc-apac", "value_previous": None}
        ]
        assert updated["attributes"][1:] == [
            {
                "action": "UPDATED",
                "kind": "List",
                "name": "name__owners",
                "value": "network-apac",
                "value_previous": "dc-apac",
            }
        ]
        stored = updated["payload"]["data"]["changelog"]["attributes"]["name"]["properties"]["owner"]
        assert (stored["value"], stored["value_previous"]) == (network.id, apac.id)
        assert listed["attributes"] == [
            {
                "action": "UNCHANGED",
                "kind": "Text",
                "name": "name",
                "value": "tenant-attribute-owners",
                "value_previous": "tenant-attribute-owners",
            },
            {
                "action": "UPDATED",
                "kind": "List",
                "name": "name__owners",
                "value": f"{first.name.value}, {second.name.value}",
                "value_previous": "network-apac",
            },
        ]
        stored = listed["payload"]["data"]["changelog"]["attributes"]["name"]["properties"]["owners"]
        assert (stored["value"], stored["value_previous"]) == (f'["{first.id}","{second.id}"]', f'["{network.id}"]')

    async def test_activity_log_shows_the_owners_that_a_user_sets_in_place_of_the_same_copy_from_a_template(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        group = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-template")
        template = await add_node(db=db, kind="TemplateTestRouter", template_name="router-template")
        router_schema = registry.schema.get_node_schema(name="TestRouter", branch=main_branch)
        for holder in (NODE_TARGET_HOLDER, HolderKey.for_field(schema=router_schema, field_name="tags", given=True)):
            assert holder
            await write_owners(db=db, branch=main_branch, node_id=template.id, owner_ids=(group.id,), holder=holder)
        router = await create_node(
            data={"name": "router-from-template", "object_template": {"id": template.id}},
            db=db,
            branch=main_branch,
            schema=router_schema,
        )

        events = await set_owners(
            db=db,
            branch=main_branch,
            session=session_admin_scope_class,
            node_id=router.id,
            owner_ids=[group.id],
            mutation=SET_ROUTER_OWNERS,
        )
        await send_events(client=prefect_client, events=events)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=router.id)

        [event] = events
        assert changes[str(event.meta.id)]["attributes"] == [
            {
                "action": "UNCHANGED",
                "kind": "List",
                "name": name,
                "value": "dc-template",
                "value_previous": "dc-template",
            }
            for name in ("node_metadata__owners", "tags__owners")
        ]

    async def test_activity_log_shows_the_display_labels_of_the_sources_of_an_attribute(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        amer = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc-amer")
        network = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-amer")
        tenant = await add_node(db=db, kind="TestTenant", name="tenant-attribute-sources")
        first, second = sorted([amer, network], key=lambda group: group.id)

        events = []
        for sources in ([first, second], [amer]):
            events += await set_owners(
                db=db,
                branch=main_branch,
                session=session_admin_scope_class,
                node_id=tenant.id,
                owner_ids=[],
                mutation=SET_NAME_SOURCES,
                variables={"sources": [{"id": source.id} for source in sources]},
            )
        await send_events(client=prefect_client, events=events)
        await network.delete(db=db)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=tenant.id)

        labels = {amer.id: "dc-amer", network.id: "deleted source"}
        both = f"{labels[first.id]}, {labels[second.id]}"
        added, updated = (changes[str(event.meta.id)] for event in events)
        assert added["attributes"][1:] == [
            {"action": "ADDED", "kind": "List", "name": "name__sources", "value": both, "value_previous": None}
        ]
        assert updated["attributes"][1:] == [
            {"action": "UPDATED", "kind": "List", "name": "name__sources", "value": "dc-amer", "value_previous": both}
        ]

    async def test_activity_log_reads_the_label_of_a_source_on_the_branch_of_the_event(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        tenant = await add_node(db=db, kind="TestTenant", name="tenant-branch-source")
        branch = await create_branch(db=db, branch_name="feat")
        template = await Node.init(db=db, branch=branch, schema="TemplateTestSite")
        await template.new(db=db, template_name="template-on-branch")
        await template.save(db=db)

        event_service = MemoryInfrahubEvent()
        service = await InfrahubServices.new(event=event_service, workflow=WorkflowLocalExecution())
        gql_params = await prepare_graphql_params(
            db=db, branch=branch, service=service, account_session=session_admin_scope_class
        )
        result = await graphql(
            schema=gql_params.schema,
            source=SET_SOURCES,
            context_value=gql_params.context,
            variable_values={"id": tenant.id, "sources": [{"id": template.id}]},
        )
        assert result.errors is None, result.errors
        assert gql_params.context.background
        await gql_params.context.background()
        await send_events(client=prefect_client, events=event_service.events)

        gql_params = await prepare_graphql_params(db=db, branch=main_branch, account_session=session_admin_scope_class)
        result = await graphql(
            schema=gql_params.schema,
            source=QUERY_BRANCH_CHANGES,
            context_value=gql_params.context,
            variable_values={"ids": [tenant.id], "branches": [branch.name]},
        )

        assert result.errors is None, result.errors
        assert result.data
        assert [edge["node"]["attributes"] for edge in result.data["InfrahubEvent"]["edges"]] == [
            [{"name": "node_metadata__sources", "value": "template-on-branch"}]
        ]

    async def test_activity_log_shows_a_deleted_source_that_a_profile_gives_as_a_source(
        self,
        db: InfrahubDatabase,
        main_branch: Branch,
        session_admin_scope_class: AccountSession,
        prefect_client: PrefectClient,
    ) -> None:
        sync = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="sync-given")
        network = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="network-given")
        profile = await add_node(db=db, kind="ProfileTestTenant", profile_name="profile-gives-sources")
        first, second = sorted([sync, network], key=lambda group: group.id)

        events = []
        for sources in ([first, second], [sync]):
            events += await set_owners(
                db=db,
                branch=main_branch,
                session=session_admin_scope_class,
                node_id=profile.id,
                owner_ids=[],
                mutation=SET_TARGET_SOURCES,
                variables={"sources": [{"id": source.id} for source in sources]},
            )
        await send_events(client=prefect_client, events=events)
        await network.delete(db=db)

        changes = await read_changes(db=db, branch=main_branch, session=session_admin_scope_class, node_id=profile.id)

        labels = {sync.id: "sync-given", network.id: "deleted source"}
        both = f"{labels[first.id]}, {labels[second.id]}"
        added, updated = (changes[str(event.meta.id)] for event in events)
        name = "node_metadata__target_sources"
        assert [entry for entry in added["attributes"] if entry["name"] == name] == [
            {"action": "ADDED", "kind": "List", "name": name, "value": both, "value_previous": None}
        ]
        assert [entry for entry in updated["attributes"] if entry["name"] == name] == [
            {"action": "UPDATED", "kind": "List", "name": name, "value": "sync-given", "value_previous": both}
        ]
