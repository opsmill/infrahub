from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import initialize_registry
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import ValidationError
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.mutations.resource_manager.number_pools.pool import RESOURCE_POOL_TARGET_REFUSED
from tests.helpers.graphql import graphql
from tests.helpers.schema import TICKET

from .helpers import (
    CREATE_NUMBER_POOL,
    CREATE_NUMBER_POOL_WITH_BOUNDS,
    INVALID_RANGES_CASES,
    NULL_RANGES_REFUSAL,
    RANGES_WITH_BOUNDS_CASES,
    BoundsCase,
    InvalidRangesCase,
    RangesWithBoundsCase,
    bounds_input,
    create_pool,
    execute,
    range_bounds,
    range_details,
    shorthand,
    ticket_pool_input,
)


@dataclass(frozen=True, kw_only=True)
class ResourcePoolTargetCase:
    name: str
    kind: str
    attribute_name: str


RESOURCE_POOL_TARGET_CASES = [
    ResourcePoolTargetCase(name="number_pool", kind=InfrahubKind.NUMBERPOOL, attribute_name="start_range"),
    ResourcePoolTargetCase(name="number_pool_range", kind=InfrahubKind.NUMBERPOOLRANGE, attribute_name="start"),
]


@dataclass(frozen=True, kw_only=True)
class OneBoundCase:
    name: str
    bounds: dict[str, Any]
    expected_range: tuple[int | None, int | None]


ONE_BOUND_CASES = [
    OneBoundCase(name="start_only", bounds={"start_range": {"value": 1}}, expected_range=(1, None)),
    OneBoundCase(name="end_only", bounds={"end_range": {"value": 9}}, expected_range=(None, 9)),
    OneBoundCase(
        name="start_null", bounds={"start_range": {"value": None}, "end_range": {"value": 9}}, expected_range=(None, 9)
    ),
    OneBoundCase(
        name="end_null", bounds={"start_range": {"value": 1}, "end_range": {"value": None}}, expected_range=(1, None)
    ),
]


NO_BOUNDS_CASES = [
    BoundsCase(name="neither_spelling", bounds={}),
    BoundsCase(name="both_null", bounds={"start_range": {"value": None}, "end_range": {"value": None}}),
    BoundsCase(name="empty_inputs", bounds={"start_range": {}, "end_range": {}}),
]


QUERY_POOL_WITH_RANGES = """
query PoolWithRanges($id: ID!) {
  CoreNumberPool(ids: [$id]) {
    edges {
      node {
        start_range { value }
        end_range { value }
        ranges { edges { node { start { value } end { value } allocation_weight { value } } } }
      }
    }
  }
}
"""


class TestNumberPoolCreate:
    """Bounds validation on pool creation.

    The schema is loaded once for the class; every test creates pools under names of its own.
    """

    @pytest.mark.parametrize("case", ONE_BOUND_CASES, ids=lambda case: case.name)
    async def test_create_with_one_bound_leaves_the_other_open(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: OneBoundCase,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={"data": ticket_pool_input(name=f"bounds-pool-{case.name}", bounds=case.bounds)},
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == case.expected_range
        assert created["ranges"]["count"] == 1
        assert await range_bounds(db=db, pool_id=created["id"]) == [case.expected_range]

    @pytest.mark.parametrize("case", NO_BOUNDS_CASES, ids=lambda case: case.name)
    async def test_create_without_bounds_yields_one_open_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: BoundsCase,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={"data": ticket_pool_input(name=f"open-pool-{case.name}", bounds=case.bounds)},
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == (None, None)
        assert created["ranges"]["count"] == 1
        assert await range_bounds(db=db, pool_id=created["id"]) == [(None, None)]

    async def test_create_with_empty_ranges_yields_a_pool_without_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={"data": ticket_pool_input(name="empty-ranges-pool", bounds={"ranges": {"peers": []}})},
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == (None, None)
        assert created["ranges"]["count"] == 0
        assert await range_bounds(db=db, pool_id=created["id"]) == []

    async def test_create_with_ranges_creates_each_of_them(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={
                "data": ticket_pool_input(
                    name="several-ranges-pool",
                    bounds={
                        "ranges": {
                            "peers": [{"start": 205, "end": 300}, {"start": 100, "end": 200, "allocation_weight": 10}]
                        }
                    },
                )
            },
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == (None, None)
        assert created["ranges"]["count"] == 2
        assert [item[1:] for item in await range_details(db=db, pool_id=created["id"])] == [
            (100, 200, 10),
            (205, 300, None),
        ]

    async def test_create_with_one_range_mirrors_it_into_the_shorthand(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={
                "data": ticket_pool_input(
                    name="single-range-pool", bounds={"ranges": {"peers": [{"start": 5, "end": 9}]}}
                )
            },
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == (5, 9)
        assert created["ranges"]["count"] == 1
        assert await shorthand(db=db, pool_id=created["id"]) == (5, 9)

    @pytest.mark.parametrize("case", INVALID_RANGES_CASES, ids=lambda case: case.name)
    async def test_create_with_invalid_ranges_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: InvalidRangesCase,
    ) -> None:
        pools_before = await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
        ranges_before = await NodeManager.count(
            db=db, schema=InfrahubKind.NUMBERPOOLRANGE, branch=default_branch_scope_class
        )

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={
                "data": ticket_pool_input(name=f"invalid-ranges-pool-{case.name}", bounds={"ranges": case.ranges})
            },
        )

        assert [error.message for error in result.errors or []] == [case.expected_error]
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
            == pools_before
        )
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOLRANGE, branch=default_branch_scope_class)
            == ranges_before
        )

    async def test_create_with_bounds_creates_the_single_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="one-range-pool",
            bounds=bounds_input(start=10, end=20),
        )

        read = await execute(
            db=db, branch=default_branch_scope_class, source=QUERY_POOL_WITH_RANGES, variables={"id": pool_id}
        )

        assert not read.errors
        assert read.data
        node = read.data["CoreNumberPool"]["edges"][0]["node"]
        assert (node["start_range"]["value"], node["end_range"]["value"]) == (10, 20)
        assert [
            (edge["node"]["start"]["value"], edge["node"]["end"]["value"], edge["node"]["allocation_weight"]["value"])
            for edge in node["ranges"]["edges"]
        ] == [(10, 20, None)]

    async def test_create_accepts_equal_bounds(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={"data": ticket_pool_input(name="equal-bounds-pool", bounds=bounds_input(start=5, end=5))},
        )

        assert not result.errors
        assert result.data
        created = result.data["CoreNumberPoolCreate"]["object"]
        assert (created["start_range"]["value"], created["end_range"]["value"]) == (5, 5)
        assert created["ranges"]["count"] == 1
        assert await range_bounds(db=db, pool_id=created["id"]) == [(5, 5)]

    @pytest.mark.parametrize("case", RANGES_WITH_BOUNDS_CASES, ids=lambda case: case.name)
    async def test_create_refuses_bounds_combined_with_ranges(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: RangesWithBoundsCase,
    ) -> None:
        pools_before = await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={
                "data": ticket_pool_input(
                    name=f"both-spellings-pool-{case.name}",
                    bounds=bounds_input(start=1, end=9) | {"ranges": case.ranges},
                )
            },
        )

        assert [error.message for error in result.errors or []] == [case.expected_error]
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
            == pools_before
        )

    async def test_number_pool_creation_errors(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pools_before = await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
        ranges_before = await NodeManager.count(
            db=db, schema=InfrahubKind.NUMBERPOOLRANGE, branch=default_branch_scope_class
        )
        gql_params = await prepare_graphql_params(db=db, branch=default_branch_scope_class)

        no_model = await graphql(
            schema=gql_params.schema,
            source=CREATE_NUMBER_POOL,
            context_value=gql_params.context,
            root_value=None,
            variable_values={
                "name": "pool1",
                "node": "TestNotHere",
                "node_attribute": "ticket_id",
                "start_range": 1,
                "end_range": 3,
            },
        )
        not_a_node = await graphql(
            schema=gql_params.schema,
            source=CREATE_NUMBER_POOL,
            context_value=gql_params.context,
            root_value=None,
            variable_values={
                "name": "pool1",
                "node": "ProfileTestingTicket",
                "node_attribute": "ticket_id",
                "start_range": 1,
                "end_range": 3,
            },
        )

        missing_attribute = await graphql(
            schema=gql_params.schema,
            source=CREATE_NUMBER_POOL,
            context_value=gql_params.context,
            root_value=None,
            variable_values={
                "name": "pool1",
                "node": "TestingTicket",
                "node_attribute": "not_here",
                "start_range": 1,
                "end_range": 3,
            },
        )
        wrong_attribute = await graphql(
            schema=gql_params.schema,
            source=CREATE_NUMBER_POOL,
            context_value=gql_params.context,
            root_value=None,
            variable_values={
                "name": "pool1",
                "node": "TestingTicket",
                "node_attribute": "description",
                "start_range": 1,
                "end_range": 3,
            },
        )

        invalid_range = await graphql(
            schema=gql_params.schema,
            source=CREATE_NUMBER_POOL,
            context_value=gql_params.context,
            root_value=None,
            variable_values={
                "name": "pool1",
                "node": "TestingTicket",
                "node_attribute": "ticket_id",
                "start_range": 10,
                "end_range": 5,
            },
        )

        assert no_model.errors
        assert "The selected model does not exist" in str(no_model.errors[0])
        assert not_a_node.errors
        assert "The selected model is not a Node" in str(not_a_node.errors[0])
        assert missing_attribute.errors
        assert "The selected attribute doesn't exist in the selected" in str(missing_attribute.errors[0])
        assert wrong_attribute.errors
        assert "The selected attribute is not of the kind Number" in str(wrong_attribute.errors[0])
        assert invalid_range.errors
        assert "start_range can't be larger than end_range" in str(invalid_range.errors[0])
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
            == pools_before
        )
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOLRANGE, branch=default_branch_scope_class)
            == ranges_before
        )

    async def test_pool_created_with_bounds_hands_out_numbers_from_its_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        await initialize_registry(db=db)
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="allocating-pool",
            bounds=bounds_input(start=100, end=101),
        )

        allocated = []
        for title in ("first", "second"):
            ticket = await Node.init(db=db, schema=TICKET.kind)
            await ticket.new(db=db, title=title, ticket_id={"from_pool": {"id": pool_id}})
            await ticket.save(db=db)
            allocated.append(ticket.get_attribute("ticket_id").value)

        assert allocated == [100, 101]
        exhausted = await Node.init(db=db, schema=TICKET.kind)
        with pytest.raises(ValidationError) as exc_info:
            await exhausted.new(db=db, title="third", ticket_id={"from_pool": {"id": pool_id}})

        assert exc_info.value.message == (
            f"Pool allocating-pool ({pool_id}) has no free number left in its ranges. at ticket_id.from_pool"
        )

    async def test_pool_created_with_ranges_hands_out_numbers_from_the_heaviest_range_first(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        await initialize_registry(db=db)
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="weighted-allocating-pool",
            bounds={"ranges": {"peers": [{"start": 1, "end": 1}, {"start": 500, "end": 500, "allocation_weight": 10}]}},
        )

        allocated = []
        for title in ("first", "second"):
            ticket = await Node.init(db=db, schema=TICKET.kind)
            await ticket.new(db=db, title=title, ticket_id={"from_pool": {"id": pool_id}})
            await ticket.save(db=db)
            allocated.append(ticket.get_attribute("ticket_id").value)

        assert allocated == [500, 1]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RESOURCE_POOL_TARGET_CASES])
    async def test_create_for_a_resource_pool_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: ResourcePoolTargetCase,
    ) -> None:
        pools_before = await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL,
            variables={
                "name": f"pool-over-{case.name}",
                "node": case.kind,
                "node_attribute": case.attribute_name,
                "start_range": 1,
                "end_range": 3,
            },
        )

        assert [error.message for error in result.errors or []] == [RESOURCE_POOL_TARGET_REFUSED]
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
            == pools_before
        )

    async def test_create_with_null_ranges_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pools_before = await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=CREATE_NUMBER_POOL_WITH_BOUNDS,
            variables={"data": ticket_pool_input(name="null-ranges-pool", bounds={"ranges": None})},
        )

        assert [error.message for error in result.errors or []] == [NULL_RANGES_REFUSAL]
        assert (
            await NodeManager.count(db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class)
            == pools_before
        )

    async def test_create_with_a_single_range_keeps_the_properties_sent_on_the_mirrored_bounds(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="protected-bounds-pool",
            bounds={
                "ranges": {"peers": [{"start": 1, "end": 9}]},
                "start_range": {"is_protected": True},
                "end_range": {"is_protected": True},
            },
        )

        pool = await NodeManager.get_one(
            db=db, id=pool_id, kind=InfrahubKind.NUMBERPOOL, branch=default_branch_scope_class, raise_on_error=True
        )
        assert [
            (attribute.value, attribute.is_protected)
            for attribute in (pool.get_attribute("start_range"), pool.get_attribute("end_range"))
        ] == [(1, True), (9, True)]
