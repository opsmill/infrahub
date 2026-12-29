from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import InfrahubKind, RelationshipCardinality, RelationshipKind
from infrahub.core.initialization import create_branch
from infrahub.core.node.resource_manager.ip_address_pool import CoreIPAddressPool
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.events.node_action import NodeMutatedEvent
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.component.graphql.mutations.report_changes._schema import (
    LABEL,
    PORT,
    PORT_KIND,
    ROUTER,
    ROUTER_KIND,
    SITE,
    SITE_KIND,
)
from tests.helpers.affected_nodes import expected_entries_from_events, response_entries, run_mutation_and_capture
from tests.helpers.graphql import graphql
from tests.helpers.nodes import create_node
from tests.helpers.schema import load_schema

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

SERVER_KIND = "TestingServer"
SERVER_ADDRESS_KIND = "TestingServerAddress"

SERVER = NodeSchema(
    name="Server",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="primary_address",
            peer=SERVER_ADDRESS_KIND,
            identifier="server__address",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

SERVER_ADDRESS = NodeSchema(
    name="ServerAddress",
    namespace="Testing",
    default_filter="address__value",
    display_label="address__value",
    inherit_from=[InfrahubKind.IPADDRESS],
    relationships=[
        RelationshipSchema(
            name="server",
            peer=SERVER_KIND,
            identifier="server__address",
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

REPORT_FIELDS = "ok action affected_nodes { id kind action display_label hfid }"

CREATE_ROUTER = f"""
mutation CreateRouter($name: String!, $groups: [RelatedNodeInput]) {{
    TestingRouterCreate(data: {{name: {{value: $name}}, member_of_groups: {{peers: $groups}}}}) {{ {REPORT_FIELDS} }}
}}
"""

UPDATE_ROUTER_SITE = f"""
mutation UpdateRouter($id: String!, $site: String!) {{
    TestingRouterUpdate(data: {{id: $id, site: {{peer: {{id: $site}}}}}}) {{ {REPORT_FIELDS} }}
}}
"""

UPDATE_ROUTER_DESCRIPTION = f"""
mutation UpdateRouter($id: String!, $description: String!) {{
    TestingRouterUpdate(data: {{id: $id, description: {{value: $description}}}}) {{ {REPORT_FIELDS} }}
}}
"""

UPSERT_ROUTER = f"""
mutation UpsertRouter($name: String!, $description: String!) {{
    TestingRouterUpsert(data: {{name: {{value: $name}}, description: {{value: $description}}}}) {{ {REPORT_FIELDS} }}
}}
"""

UPSERT_ROUTER_FROM_TEMPLATE = f"""
mutation UpsertRouter($name: String!, $template: String!, $site: String!) {{
    TestingRouterUpsert(
        data: {{name: {{value: $name}}, object_template: {{peer: {{id: $template}}}}, site: {{peer: {{id: $site}}}}}}
    ) {{ {REPORT_FIELDS} }}
}}
"""

CREATE_TWO_ROUTERS = f"""
mutation CreateRouters($group: String!) {{
    first: TestingRouterCreate(
        data: {{name: {{value: "r1"}}, member_of_groups: {{peers: [{{id: $group}}]}}}}
    ) {{ {REPORT_FIELDS} object {{ id }} }}
    second: TestingRouterCreate(data: {{name: {{value: "r2"}}}}) {{ {REPORT_FIELDS} object {{ id }} }}
}}
"""

CREATE_SERVER_FROM_POOL = f"""
mutation CreateServer($name: String!, $pool: String!) {{
    TestingServerCreate(
        data: {{name: {{value: $name}}, primary_address: {{peer: {{from_pool: {{id: $pool}}}}}}}}
    ) {{ {REPORT_FIELDS} object {{ id primary_address {{ node {{ id }} }} }} }}
}}
"""

CREATE_IPADDRESS = f"""
mutation CreateAddress($address: String!) {{
    IpamIPAddressCreate(data: {{address: {{value: $address}}}}) {{ {REPORT_FIELDS} object {{ id }} }}
}}
"""


@pytest.fixture
async def router_schema(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[ROUTER, PORT, SITE, LABEL]))


def node_mutation_events(events: list[Any]) -> list[NodeMutatedEvent]:
    return [event for event in events if isinstance(event, NodeMutatedEvent)]


async def test_upsert_from_an_object_template_lists_the_node_its_components_and_the_updated_peers(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
) -> None:
    site = await create_node(db=db, branch=default_branch, kind=SITE_KIND, name="Lakeside")
    template = await create_node(db=db, branch=default_branch, kind=f"Template{ROUTER_KIND}", template_name="edge")
    port_templates = [
        await create_node(
            db=db,
            branch=default_branch,
            kind=f"Template{PORT_KIND}",
            template_name=f"edge {name}",
            name=name,
            router=template,
        )
        for name in ("eth0", "eth1")
    ]

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPSERT_ROUTER_FROM_TEMPLATE,
        variables={"name": "r1", "template": template.get_id(), "site": site.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingRouterUpsert"]
    router = await registry.manager.get_one_by_default_filter(db=db, id="r1", kind=ROUTER_KIND, branch=default_branch)
    assert router
    ports = await router.ports.get_peers(db=db)
    assert len(ports) == len(port_templates)
    expected = {
        (router.get_id(), "CREATED"),
        *((port_id, "CREATED") for port_id in ports),
        (site.get_id(), "UPDATED"),
        (template.get_id(), "UPDATED"),
    }
    assert payload["action"] == "CREATED"
    assert response_entries(affected_nodes=payload["affected_nodes"]) == expected
    assert expected_entries_from_events(events=captured.events) == expected


async def test_create_with_a_group_lists_the_node_and_the_group_once_each(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
) -> None:
    group = await create_node(db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="edge-routers")

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=CREATE_ROUTER,
        variables={"name": "r1", "groups": [{"id": group.get_id()}]},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingRouterCreate"]
    affected_nodes = payload["affected_nodes"]
    router_id = next(node["id"] for node in affected_nodes if node["kind"] == ROUTER_KIND)
    expected = {(router_id, "CREATED"), (group.get_id(), "UPDATED")}
    assert payload["action"] == "CREATED"
    assert response_entries(affected_nodes=affected_nodes) == expected
    assert expected_entries_from_events(events=captured.events) == expected
    assert {
        "id": router_id,
        "kind": ROUTER_KIND,
        "action": "CREATED",
        "display_label": "r1",
        "hfid": ["r1"],
    } in affected_nodes


@pytest.mark.parametrize("on_user_branch", [False, True], ids=["default_branch", "user_branch"])
async def test_update_of_a_relationship_lists_the_node_and_the_peer_that_declares_it_back(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
    on_user_branch: bool,
) -> None:
    site = await create_node(db=db, branch=default_branch, kind=SITE_KIND, name="Lakeside")
    router = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1")
    branch = await create_branch(db=db, branch_name="report-update") if on_user_branch else default_branch

    captured = await run_mutation_and_capture(
        db=db,
        branch=branch,
        account_session=session_first_account,
        source=UPDATE_ROUTER_SITE,
        variables={"id": router.get_id(), "site": site.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingRouterUpdate"]
    expected = {(router.get_id(), "UPDATED"), (site.get_id(), "UPDATED")}
    assert payload["action"] == "UPDATED"
    assert response_entries(affected_nodes=payload["affected_nodes"]) == expected
    assert expected_entries_from_events(events=captured.events) == expected


@pytest.mark.neo4j
async def test_a_created_node_that_a_link_also_updates_keeps_created(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    init_nodes_registry: None,
    session_first_account: AccountSession,
) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[SERVER, SERVER_ADDRESS]))
    namespace = await create_node(db=db, branch=default_branch, kind=InfrahubKind.NAMESPACE, name="ns1")
    prefix = await create_node(
        db=db, branch=default_branch, kind="IpamIPPrefix", prefix="10.0.0.0/24", ip_namespace=namespace
    )
    pool_schema = registry.schema.get_node_schema(name=InfrahubKind.IPADDRESSPOOL, branch=default_branch)
    pool = await CoreIPAddressPool.init(schema=pool_schema, db=db, branch=default_branch)
    await pool.new(
        db=db, name="servers", resources=[prefix], ip_namespace=namespace, default_address_type=SERVER_ADDRESS_KIND
    )
    await pool.save(db=db)

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=CREATE_SERVER_FROM_POOL,
        variables={"name": "s1", "pool": pool.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingServerCreate"]
    server_id = payload["object"]["id"]
    address_id = payload["object"]["primary_address"]["node"]["id"]
    address_actions = sorted(
        event.action.value for event in node_mutation_events(captured.events) if event.node_id == address_id
    )
    expected = {(server_id, "CREATED"), (address_id, "CREATED")}
    assert address_actions == ["created", "updated"]
    assert response_entries(affected_nodes=payload["affected_nodes"]) == expected
    assert expected_entries_from_events(events=captured.events) == expected


async def test_upsert_with_the_data_the_node_holds_reports_unchanged_and_an_empty_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
) -> None:
    await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1", description="edge")

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPSERT_ROUTER,
        variables={"name": "r1", "description": "edge"},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingRouterUpsert"]
    assert payload["action"] == "UNCHANGED"
    assert payload["affected_nodes"] == []
    assert node_mutation_events(captured.events) == []


async def test_update_with_the_values_the_node_holds_returns_an_empty_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
) -> None:
    router = await create_node(db=db, branch=default_branch, kind=ROUTER_KIND, name="r1", description="edge")

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=UPDATE_ROUTER_DESCRIPTION,
        variables={"id": router.get_id(), "description": "edge"},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["TestingRouterUpdate"]
    assert payload["action"] == "UNCHANGED"
    assert payload["affected_nodes"] == []
    assert expected_entries_from_events(events=captured.events) == set()


async def test_each_mutation_of_a_document_lists_only_its_own_nodes(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
    session_first_account: AccountSession,
) -> None:
    group = await create_node(db=db, branch=default_branch, kind=InfrahubKind.STANDARDGROUP, name="edge-routers")

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=CREATE_TWO_ROUTERS,
        variables={"group": group.get_id()},
    )

    assert captured.errors is None
    assert captured.data
    first = captured.data["first"]
    second = captured.data["second"]
    first_expected = {(first["object"]["id"], "CREATED"), (group.get_id(), "UPDATED")}
    second_expected = {(second["object"]["id"], "CREATED")}
    assert response_entries(affected_nodes=first["affected_nodes"]) == first_expected
    assert response_entries(affected_nodes=second["affected_nodes"]) == second_expected
    assert expected_entries_from_events(events=captured.events) == first_expected | second_expected


async def test_create_without_an_account_session_reports_an_empty_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    router_schema: None,
) -> None:
    memory_event = MemoryInfrahubEvent()
    service = await InfrahubServices.new(event=memory_event)
    gql_params = await prepare_graphql_params(db=db, branch=default_branch, service=service)

    result = await graphql(
        schema=gql_params.schema,
        source=CREATE_ROUTER,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"name": "r1"},
    )

    assert result.errors is None
    assert result.data
    assert result.data["TestingRouterCreate"]["action"] == "CREATED"
    assert result.data["TestingRouterCreate"]["affected_nodes"] == []


async def test_ip_address_create_outside_every_prefix_reports_an_empty_list(
    db: InfrahubDatabase,
    default_branch: Branch,
    default_ipnamespace: Node,
    register_core_models_schema: SchemaBranch,
    register_ipam_schema: SchemaBranch,
    session_first_account: AccountSession,
) -> None:
    """The IP address mutations send no event for this create, so the list is empty although a node was created."""
    default_branch.update_schema_hash()

    captured = await run_mutation_and_capture(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        source=CREATE_IPADDRESS,
        variables={"address": "192.0.2.1/24"},
    )

    assert captured.errors is None
    assert captured.data
    payload = captured.data["IpamIPAddressCreate"]
    assert payload["object"]["id"]
    assert payload["action"] == "CREATED"
    assert payload["affected_nodes"] == []
    assert captured.events == []
