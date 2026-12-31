from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.graphql import Query
from infrahub_sdk.protocols import CoreNumberPool as SdkCoreNumberPool
from infrahub_sdk.uuidt import UUIDT

from infrahub.core.constants import HashableModelState
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreNumberPool
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.exceptions import NodeNotFoundError
from infrahub.graphql.registry import registry as graphql_registry
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.registration import get_branches_with_schema_number_pool
from infrahub.pools.schema_number_pool_synchronizer import SchemaNumberPoolSynchronizer
from infrahub.pools.schema_number_pool_upserter import SchemaNumberPoolUpserter
from infrahub.pools.scoped_number_pool_reader import ScopedNumberPoolReader
from infrahub.services.adapters.cache.redis import RedisCache
from infrahub.workers.dependencies import build_cache
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema.snow import SNOW_INCIDENT, SNOW_REQUEST, SNOW_TASK
from tests.helpers.schema_load import store_the_registry_schema_hash
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.message_bus import BusSimulator

node_schema_definition = NodeSchema(
    name="NumberAttribute",
    namespace="Test",
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(
            name="assigned_number",
            kind="NumberPool",
            optional=False,
            unique=True,
            read_only=True,
            parameters=NumberPoolParameters(start_range=10, end_range=25),
        ),
    ],
)

ticket_schema_definition = NodeSchema(
    name="Ticket",
    namespace="Test",
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="ticket_id", kind="Number", optional=True),
    ],
)

ATTACH_TICKET_NUMBER = """
mutation AttachTicketNumber($id: String!, $value: BigInt!, $pool_id: String!) {
    TestTicketUpdate(data: { id: $id, ticket_id: { value: $value, from_pool: { id: $pool_id } } }) {
        object { ticket_id { value } }
    }
}
"""

CREATE_TICKET_FROM_POOL = """
mutation CreateTicketFromPool($name: String!, $ticket_id: NumberAttributeCreate!) {
    TestTicketCreate(data: { name: { value: $name }, ticket_id: $ticket_id }) {
        object { id ticket_id { value } }
    }
}
"""

number_pool_allocation_query = Query(
    query={
        "InfrahubResourcePoolAllocated": {"@filters": {"pool_id": "$pool_id", "resource_id": "$pool_id"}, "count": None}
    },
    variables={"pool_id": str},
)


class TestAttributeNumberPoolLifecycle(TestInfrahubApp):
    async def _post_schema_load_updates(self, db: InfrahubDatabase) -> None:
        upserter = SchemaNumberPoolUpserter(
            db=db, schema_manager=registry.schema, range_store_factory=NumberPoolRepository
        )
        snps = SchemaNumberPoolSynchronizer(
            db=db,
            scope_reader=ScopedNumberPoolReader(db=db),
            pool_locker=NumberPoolLock(db=db),
            schema_manager=registry.schema,
            upserter=upserter,
            range_store_factory=NumberPoolRepository,
        )
        result = await snps.run()
        await store_the_registry_schema_hash(db=db, branch_names=result.updated_branches)
        graphql_registry.clear_cache()

    @pytest.fixture(scope="class")
    def initial_schema(self) -> SchemaRoot:
        return SchemaRoot(
            version="1.0",
            generics=[SNOW_TASK],
            nodes=[node_schema_definition, SNOW_INCIDENT, SNOW_REQUEST, ticket_schema_definition],
        )

    @pytest.fixture(scope="class")
    async def initial_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        git_repos_source_dir_module_scope: Path,
        client: InfrahubClient,
        bus_simulator: BusSimulator,
        prefect_test_fixture: None,
        dependency_provider: Provider,
        initial_schema: SchemaRoot,
    ) -> None:
        with override_dependency(build_cache, RedisCache, dependency_provider=dependency_provider):
            schema_load_response = await client.schema.load(
                schemas=[initial_schema.model_dump()], wait_until_converged=True
            )
            assert not schema_load_response.errors
        await self._post_schema_load_updates(db)

    async def test_numberpool_assignment_direct_node(
        self, db: InfrahubDatabase, initial_dataset: None, client: InfrahubClient, default_branch: Branch
    ) -> None:
        test_schema = registry.schema.get_node_schema(name="TestNumberAttribute")
        test_attribute = test_schema.get_attribute(name="assigned_number")
        assert isinstance(test_attribute.parameters, NumberPoolParameters)
        number_pool_id = test_attribute.parameters.number_pool_id

        number_pool_pre = await NodeManager.find_object(
            db=db,
            kind=CoreNumberPool,
            id=number_pool_id,
        )
        assert number_pool_pre.start_range.value == 10

        incident_1 = await Node.init(db=db, schema="TestNumberAttribute")
        await incident_1.new(db=db, name="The first thing")
        await incident_1.save(db=db)

        initial_branches = get_branches_with_schema_number_pool(
            kind="TestNumberAttribute", attribute_name="assigned_number"
        )

        assert initial_branches == ["main"]
        node_schema_definition.state = HashableModelState.ABSENT
        schema = SchemaRoot(version="1.0", nodes=[node_schema_definition])
        schema_load_response = await client.schema.load(schemas=[schema.model_dump()], wait_until_converged=True)
        assert not schema_load_response.errors
        await self._post_schema_load_updates(db)

        after_purge = get_branches_with_schema_number_pool(kind="TestNumberAttribute", attribute_name="assigned_number")
        assert after_purge == []

        with pytest.raises(NodeNotFoundError):
            await NodeManager.find_object(
                db=db,
                kind=CoreNumberPool,
                id=number_pool_id,
            )

    async def test_numberpool_assignment_from_generic(
        self, db: InfrahubDatabase, initial_dataset: None, client: InfrahubClient, default_branch: Branch
    ) -> None:
        await self._post_schema_load_updates(db)

        test_schema = registry.schema.get_node_schema(name="SnowIncident")
        test_attribute = test_schema.get_attribute(name="number")
        assert isinstance(test_attribute.parameters, NumberPoolParameters)
        number_pool_id = test_attribute.parameters.number_pool_id

        number_pool_pre = await NodeManager.find_object(
            db=db,
            kind=CoreNumberPool,
            id=number_pool_id,
        )
        assert number_pool_pre.start_range.value == 1

        incident_1 = await Node.init(db=db, schema="SnowIncident")
        await incident_1.new(db=db, title="The very first incident")
        await incident_1.save(db=db)

        initial_branches = get_branches_with_schema_number_pool(kind="SnowTask", attribute_name="number")

        assert initial_branches == ["main"]
        snow_task = SNOW_TASK.duplicate()
        snow_task.state = HashableModelState.ABSENT
        snow_request = SNOW_REQUEST.duplicate()
        snow_request.state = HashableModelState.ABSENT
        snow_incident = SNOW_INCIDENT.duplicate()
        snow_incident.state = HashableModelState.ABSENT
        schema = SchemaRoot(version="1.0", generics=[snow_task], nodes=[snow_request, snow_incident])
        schema_load_response = await client.schema.load(schemas=[schema.model_dump()], wait_until_converged=True)
        assert not schema_load_response.errors
        await self._post_schema_load_updates(db)

        after_purge = get_branches_with_schema_number_pool(kind="SnowTask", attribute_name="number")
        assert after_purge == []

        with pytest.raises(NodeNotFoundError):
            await NodeManager.find_object(
                db=db,
                kind=CoreNumberPool,
                id=number_pool_id,
            )

    async def test_numberpool_existing_nodes(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        redis: dict[int, int] | None,
        default_branch: Branch,
        initial_schema: SchemaRoot,
    ) -> None:
        schema_load_response = await client.schema.load(
            schemas=[initial_schema.model_dump()], wait_until_converged=True
        )
        assert not schema_load_response.errors
        await self._post_schema_load_updates(db)

        # Create incidents to ensure there are some data into the database
        for idx in range(1, 6):
            incident = await Node.init(db=db, schema=SNOW_INCIDENT.kind)
            await incident.new(db=db, title=f"Incident #{idx}")
            await incident.save(db=db)

        pools_before = await client.all(kind=SdkCoreNumberPool, branch=default_branch.name)
        assert len(pools_before) == 1
        expected_pool_names = {("SnowTask", "number")}
        number_pool_details = {(pool.node.value, pool.node_attribute.value) for pool in pools_before}
        assert number_pool_details == expected_pool_names

        # Add a new attribute to the existing schema with a large pool
        new_schema = initial_schema.duplicate()
        incident_schema = new_schema.get(name=SNOW_INCIDENT.kind)
        incident_schema.attributes.append(
            AttributeSchema(
                name="new_number",
                kind="NumberPool",
                optional=False,
                read_only=True,
                parameters=NumberPoolParameters(start_range=10, end_range=30),
            ),
        )

        schema_load_response = await client.schema.load(schemas=[new_schema.model_dump()], wait_until_converged=True)
        assert not schema_load_response.errors
        await self._post_schema_load_updates(db)

        # Validate that the new pool has been created
        pools_after = await client.all(kind=SdkCoreNumberPool, branch=default_branch.name)
        assert len(pools_after) == 2
        expected_pool_names.add(("SnowIncident", "new_number"))
        number_pool_details = {(pool.node.value, pool.node_attribute.value) for pool in pools_after}
        assert number_pool_details == expected_pool_names

        # Validate that the existing incidents have been updated with the new number
        incidents = await registry.manager.query(db=db, branch=default_branch, schema=incident_schema)
        assert incidents[0].new_number.value == 10

        incident10 = await client.create(kind=SNOW_INCIDENT.kind, title="Incident #10", branch=default_branch.name)
        await incident10.save()

        # Ensure the calculated allocation is correct for both pools
        number_pool = [pool for pool in pools_after if pool.node_attribute.value == "number"][0]
        number_allocation = await client.execute_graphql(
            query=number_pool_allocation_query.render(), variables={"pool_id": number_pool.id}
        )
        assert number_allocation["InfrahubResourcePoolAllocated"]["count"] == 6

        new_number_pool = [pool for pool in pools_after if pool.node_attribute.value == "new_number"][0]
        new_number_allocation = await client.execute_graphql(
            query=number_pool_allocation_query.render(), variables={"pool_id": new_number_pool.id}
        )
        assert new_number_allocation["InfrahubResourcePoolAllocated"]["count"] == 6

        # Add a new attribute to the existing schema with a large pool
        new_schema2 = initial_schema.duplicate()
        incident_schema = new_schema2.get(name=SNOW_INCIDENT.kind)
        incident_schema.attributes.append(
            AttributeSchema(
                name="new_number2",
                kind="NumberPool",
                optional=False,
                read_only=True,
                parameters=NumberPoolParameters(start_range=2, end_range=4),
            ),
        )

        schema_load_response = await client.schema.load(schemas=[new_schema2.model_dump()], wait_until_converged=True)
        assert schema_load_response.errors
        assert len(schema_load_response.errors["errors"]) == 1
        assert schema_load_response.errors["errors"][0]["message"] == (
            "The size of the NumberPool is smaller than the number of existing nodes 3 < 6."
        )

    async def test_numberpool_attach_existing_numbers(
        self, db: InfrahubDatabase, initial_dataset: None, client: InfrahubClient, default_branch: Branch
    ) -> None:
        """Objects holding hand-set numbers are brought under a pool, then one of them moves to another pool."""
        pool = await client.create(
            kind="CoreNumberPool",
            name="ticket-pool",
            node=ticket_schema_definition.kind,
            node_attribute="ticket_id",
            start_range=1,
            end_range=10,
            branch=default_branch.name,
        )
        await pool.save()

        hand_set_ids = []
        for number in (1, 2):
            ticket = await client.create(
                kind=ticket_schema_definition.kind,
                name=f"hand-set {number}",
                ticket_id=number,
                branch=default_branch.name,
            )
            await ticket.save()
            hand_set_ids.append(ticket.id)
        assert await self._allocation_count(client=client, pool_id=pool.id) == 0

        for ticket_id, number in zip(hand_set_ids, (1, 2), strict=True):
            attached = await client.execute_graphql(
                query=ATTACH_TICKET_NUMBER, variables={"id": ticket_id, "value": number, "pool_id": pool.id}
            )
            assert attached["TestTicketUpdate"]["object"]["ticket_id"]["value"] == number

        provided = await client.execute_graphql(
            query=CREATE_TICKET_FROM_POOL,
            variables={"name": "provided", "ticket_id": {"value": 5, "from_pool": {"id": pool.id}}},
        )
        provided_ticket = provided["TestTicketCreate"]["object"]
        assert provided_ticket["ticket_id"]["value"] == 5

        allocated = await client.execute_graphql(
            query=CREATE_TICKET_FROM_POOL, variables={"name": "allocated", "ticket_id": {"from_pool": {"id": pool.id}}}
        )
        assert allocated["TestTicketCreate"]["object"]["ticket_id"]["value"] == 3, (
            "the attached numbers 1 and 2 are taken although no uniqueness constraint skips them"
        )
        assert await self._allocation_count(client=client, pool_id=pool.id) == 4

        await client.execute_graphql(
            query=ATTACH_TICKET_NUMBER, variables={"id": hand_set_ids[0], "value": 1, "pool_id": pool.id}
        )
        assert await self._allocation_count(client=client, pool_id=pool.id) == 4

        second_pool = await client.create(
            kind="CoreNumberPool",
            name="ticket-pool-2",
            node=ticket_schema_definition.kind,
            node_attribute="ticket_id",
            start_range=1,
            end_range=20,
            branch=default_branch.name,
        )
        await second_pool.save()
        moved = await client.execute_graphql(
            query=ATTACH_TICKET_NUMBER, variables={"id": provided_ticket["id"], "value": 5, "pool_id": second_pool.id}
        )
        assert moved["TestTicketUpdate"]["object"]["ticket_id"]["value"] == 5
        assert await self._allocation_count(client=client, pool_id=pool.id) == 3
        assert await self._allocation_count(client=client, pool_id=second_pool.id) == 1

    async def _allocation_count(self, client: InfrahubClient, pool_id: str) -> int:
        allocation = await client.execute_graphql(
            query=number_pool_allocation_query.render(), variables={"pool_id": pool_id}
        )
        return allocation["InfrahubResourcePoolAllocated"]["count"]

    @staticmethod
    def _imported_ticket_schema(number_pool_id: str) -> dict[str, Any]:
        return {
            "version": "1.0",
            "nodes": [
                {
                    "name": "ImportedTicket",
                    "namespace": "Test",
                    "attributes": [
                        {"name": "name", "kind": "Text", "unique": True},
                        {
                            "name": "number",
                            "kind": "NumberPool",
                            "read_only": True,
                            "parameters": {"ranges": [{"start": 100, "end": 110}], "number_pool_id": number_pool_id},
                        },
                    ],
                }
            ],
        }

    @staticmethod
    def _imported_ticket_pool_id() -> str | None:
        attribute = registry.schema.get_node_schema(name="TestImportedTicket").get_attribute(name="number")
        assert isinstance(attribute.parameters, NumberPoolParameters)
        return attribute.parameters.number_pool_id

    async def test_schema_load_ignores_number_pool_id_of_new_attribute(
        self, db: InfrahubDatabase, initial_dataset: None, client: InfrahubClient, default_branch: Branch
    ) -> None:
        """A pool id copied from another instance is ignored, so the attribute still gets its own pool."""
        copied_pool_id = str(UUIDT())

        schema_load_response = await client.schema.load(
            schemas=[self._imported_ticket_schema(number_pool_id=copied_pool_id)], wait_until_converged=True
        )
        assert not schema_load_response.errors
        assert [warning.message for warning in schema_load_response.warnings] == [
            "'parameters.number_pool_id' is a read-only field, the submitted value is ignored"
        ]
        await self._post_schema_load_updates(db)

        pool_id = self._imported_ticket_pool_id()
        assert pool_id is not None
        assert pool_id != copied_pool_id
        pool = await NodeManager.get_one(db=db, id=pool_id, kind=CoreNumberPool, raise_on_error=True)
        assert pool.node.value == "TestImportedTicket"
        assert pool.node_attribute.value == "number"

        ticket = await client.create(kind="TestImportedTicket", name="first", branch=default_branch.name)
        await ticket.save()
        stored_ticket = await client.get(kind="TestImportedTicket", id=ticket.id, branch=default_branch.name)
        assert stored_ticket.number.value == 100

    async def test_schema_load_keeps_pool_of_existing_attribute(
        self, db: InfrahubDatabase, initial_dataset: None, client: InfrahubClient
    ) -> None:
        """Loading another pool id for an attribute that already has a pool is accepted and keeps the stored pool."""
        stored_pool_id = self._imported_ticket_pool_id()
        assert stored_pool_id is not None

        schema_load_response = await client.schema.load(
            schemas=[self._imported_ticket_schema(number_pool_id=str(UUIDT()))], wait_until_converged=True
        )
        assert not schema_load_response.errors
        assert [warning.message for warning in schema_load_response.warnings] == [
            "'parameters.number_pool_id' is a read-only field, the submitted value is ignored"
        ]
        await self._post_schema_load_updates(db)

        assert self._imported_ticket_pool_id() == stored_pool_id
