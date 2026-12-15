from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk import Config, InfrahubClient, InfrahubClientSync
from infrahub_sdk.node import AffectedNode, DeleteResult, NodeMutationAction, SaveResult

from infrahub.core.constants import RelationshipCardinality, RelationshipDeleteBehavior, RelationshipKind
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    import httpx
    from infrahub_sdk.types import HTTPMethod

    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator
    from tests.helpers.test_client import InfrahubTestClient

ITEM_KIND = "TestingStockItem"
OWNER_KIND = "TestingOwner"
VEHICLE_KIND = "TestingVehicle"
RESIDENCE_KIND = "TestingResidence"

SYNC_NODE_COUNT = 5
BATCH_NODE_COUNT = 4

STOCK_ITEM = NodeSchema(
    name="StockItem",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="description", kind="Text", optional=True),
    ],
)

OWNER = NodeSchema(
    name="Owner",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="vehicles",
            peer=VEHICLE_KIND,
            identifier="owner__vehicle",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
            on_delete=RelationshipDeleteBehavior.CASCADE,
        ),
        RelationshipSchema(
            name="home",
            peer=RESIDENCE_KIND,
            identifier="owner__home",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

VEHICLE = NodeSchema(
    name="Vehicle",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="owner",
            peer=OWNER_KIND,
            identifier="owner__vehicle",
            kind=RelationshipKind.ATTRIBUTE,
            cardinality=RelationshipCardinality.ONE,
            optional=True,
        ),
    ],
)

RESIDENCE = NodeSchema(
    name="Residence",
    namespace="Testing",
    default_filter="name__value",
    display_label="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(
            name="residents",
            peer=OWNER_KIND,
            identifier="owner__home",
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        ),
    ],
)

REPORT_CHANGES_SCHEMA = SchemaRoot(nodes=[STOCK_ITEM, OWNER, VEHICLE, RESIDENCE])


class RecordingRequester:
    """Record the URL of each request, then send it to the test server."""

    def __init__(self, test_client: InfrahubTestClient) -> None:
        self.test_client = test_client
        self.urls: list[str] = []

    async def __call__(
        self, url: str, method: HTTPMethod, headers: dict[str, Any], timeout: int, payload: dict | None = None
    ) -> httpx.Response:
        self.urls.append(url)
        return await self.test_client.async_request(
            url=url, method=method, headers=headers, timeout=timeout, payload=payload
        )


def item_entry(item_id: str | None, name: str, action: NodeMutationAction) -> AffectedNode:
    assert item_id
    return AffectedNode(id=item_id, kind=ITEM_KIND, action=action, display_label=name, hfid=[name])


class TestSdkReportChanges(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
    ) -> None:
        await load_schema(db, schema=REPORT_CHANGES_SCHEMA, update_db=True)

    @pytest.fixture(scope="class")
    def client_sync(self, test_client: InfrahubTestClient, api_admin_token: str) -> InfrahubClientSync:
        return InfrahubClientSync(config=Config(api_token=api_admin_token, sync_requester=test_client.sync_request))

    async def test_upsert_reports_created_then_unchanged_then_updated(
        self, initial_dataset: None, client: InfrahubClient
    ) -> None:
        first = await client.create(kind=ITEM_KIND, name="item-async", description="first")
        created = await first.save(allow_upsert=True, report_changes=True)

        assert created == SaveResult(
            outcome=NodeMutationAction.CREATED,
            affected_nodes=[item_entry(item_id=first.id, name="item-async", action=NodeMutationAction.CREATED)],
        )

        again = await client.create(kind=ITEM_KIND, name="item-async", description="first")
        unchanged = await again.save(allow_upsert=True, report_changes=True)

        assert unchanged == SaveResult(outcome=NodeMutationAction.UNCHANGED, affected_nodes=[])
        assert again.id == first.id

        changed = await client.create(kind=ITEM_KIND, name="item-async", description="second")
        updated = await changed.save(allow_upsert=True, report_changes=True)

        assert updated == SaveResult(
            outcome=NodeMutationAction.UPDATED,
            affected_nodes=[item_entry(item_id=first.id, name="item-async", action=NodeMutationAction.UPDATED)],
        )

    async def test_upsert_with_the_sync_client_reports_created_then_unchanged_then_updated(
        self, initial_dataset: None, client_sync: InfrahubClientSync
    ) -> None:
        def upsert(description: str) -> tuple[str | None, SaveResult]:
            node = client_sync.create(kind=ITEM_KIND, name="item-sync", description=description)
            result = node.save(allow_upsert=True, report_changes=True)
            return node.id, result

        # The sync requester waits on the test server's event loop, so it must run outside that loop.
        item_id, created = await asyncio.to_thread(upsert, "first")
        _, unchanged = await asyncio.to_thread(upsert, "first")
        _, updated = await asyncio.to_thread(upsert, "second")

        assert created == SaveResult(
            outcome=NodeMutationAction.CREATED,
            affected_nodes=[item_entry(item_id=item_id, name="item-sync", action=NodeMutationAction.CREATED)],
        )
        assert unchanged == SaveResult(outcome=NodeMutationAction.UNCHANGED, affected_nodes=[])
        assert updated == SaveResult(
            outcome=NodeMutationAction.UPDATED,
            affected_nodes=[item_entry(item_id=item_id, name="item-sync", action=NodeMutationAction.UPDATED)],
        )

    async def test_delete_lists_the_cascaded_nodes_and_the_peer_that_declares_the_relationship_back(
        self, initial_dataset: None, client: InfrahubClient
    ) -> None:
        home = await client.create(kind=RESIDENCE_KIND, name="Lakeside")
        await home.save()
        owner = await client.create(kind=OWNER_KIND, name="Alice", home=home)
        await owner.save()
        car = await client.create(kind=VEHICLE_KIND, name="Volvo", owner=owner)
        await car.save()
        bike = await client.create(kind=VEHICLE_KIND, name="Bianchi", owner=owner)
        await bike.save()

        result = await owner.delete(report_changes=True)

        assert isinstance(result, DeleteResult)
        assert {(node.id, node.action) for node in result.affected_nodes} == {
            (owner.id, NodeMutationAction.DELETED),
            (car.id, NodeMutationAction.DELETED),
            (bike.id, NodeMutationAction.DELETED),
            (home.id, NodeMutationAction.UPDATED),
        }
        assert len(result.affected_nodes) == 4

    async def test_rerun_of_a_sync_over_unchanged_nodes_reports_nothing_with_one_request_per_node(
        self,
        initial_dataset: None,
        client: InfrahubClient,
        test_client: InfrahubTestClient,
        api_admin_token: str,
    ) -> None:
        names = [f"synced-{index}" for index in range(SYNC_NODE_COUNT)]
        for name in names:
            node = await client.create(kind=ITEM_KIND, name=name, description="synced")
            await node.save(allow_upsert=True)

        requester = RecordingRequester(test_client=test_client)
        rerun_client = InfrahubClient(config=Config(api_token=api_admin_token, requester=requester))
        await rerun_client.schema.get(kind=ITEM_KIND)
        requester.urls.clear()

        results: list[SaveResult] = []
        for name in names:
            node = await rerun_client.create(kind=ITEM_KIND, name=name, description="synced")
            results.append(await node.save(allow_upsert=True, report_changes=True))

        outcomes = [result.outcome for result in results]
        assert outcomes.count(NodeMutationAction.CREATED) == 0
        assert outcomes.count(NodeMutationAction.UPDATED) == 0
        assert sum(len(result.affected_nodes) for result in results) == 0
        assert len(requester.urls) == SYNC_NODE_COUNT

    async def test_batch_of_saves_returns_one_save_result_per_node(
        self, initial_dataset: None, client: InfrahubClient
    ) -> None:
        batch = await client.create_batch()
        names_by_node: dict[int, str] = {}
        for index in range(BATCH_NODE_COUNT):
            name = f"batched-{index}"
            node = await client.create(kind=ITEM_KIND, name=name)
            names_by_node[id(node)] = name
            batch.add(task=node.save, node=node, report_changes=True)

        pairs = [(node, result) async for node, result in batch.execute()]

        assert {id(node) for node, _ in pairs} == set(names_by_node)
        assert len(pairs) == BATCH_NODE_COUNT
        for node, result in pairs:
            assert result == SaveResult(
                outcome=NodeMutationAction.CREATED,
                affected_nodes=[
                    item_entry(item_id=node.id, name=names_by_node[id(node)], action=NodeMutationAction.CREATED)
                ],
            )

    async def test_batch_of_saves_with_the_sync_client_returns_one_save_result_per_node(
        self, initial_dataset: None, client_sync: InfrahubClientSync
    ) -> None:
        names_by_node: dict[int, str] = {}

        def run_batch() -> list[tuple[Any, Any]]:
            batch = client_sync.create_batch()
            for index in range(BATCH_NODE_COUNT):
                name = f"batched-sync-{index}"
                node = client_sync.create(kind=ITEM_KIND, name=name)
                names_by_node[id(node)] = name
                batch.add(task=node.save, node=node, report_changes=True)
            return list(batch.execute())

        pairs = await asyncio.to_thread(run_batch)

        assert {id(node) for node, _ in pairs} == set(names_by_node)
        assert len(pairs) == BATCH_NODE_COUNT
        for node, result in pairs:
            assert result == SaveResult(
                outcome=NodeMutationAction.CREATED,
                affected_nodes=[
                    item_entry(item_id=node.id, name=names_by_node[id(node)], action=NodeMutationAction.CREATED)
                ],
            )
