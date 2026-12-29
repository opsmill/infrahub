from dataclasses import dataclass
from typing import Any

from graphql import ExecutionResult

from infrahub.auth.session import AccountSession
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.mutations.resource_manager.number_pools.pool import SHORTHAND_WITH_RANGES
from infrahub.pools.number_pool_repository import NumberPoolRepository
from tests.helpers.graphql import graphql

CREATE_NUMBER_POOL = """
mutation CreateNumberPool(
    $name: String!,
    $node: String!,
    $node_attribute: String!,
    $start_range: BigInt,
    $end_range: BigInt
  ) {
  CoreNumberPoolCreate(
    data: {
      name: {value: $name},
      node:{value: $node},
      node_attribute: {value: $node_attribute},
      start_range: {value: $start_range},
      end_range: {value: $end_range}
    }
  ) {
    object {
      display_label
      id
    }
  }
}
"""


UPDATE_NUMBER_POOL = """
mutation UpdateNumberPool(
    $id: String!,
    $name: String,
    $node: String,
    $node_attribute: String,
    $start_range: BigInt,
    $end_range: BigInt
  ) {
  CoreNumberPoolUpdate(
    data: {
      id: $id,
      name: {value: $name},
      node:{value: $node},
      node_attribute: {value: $node_attribute},
      start_range: {value: $start_range},
      end_range: {value: $end_range}
    }
  ) {
    object {
      display_label
      id
      end_range { value }
    }
  }
}
"""


DELETE_NUMBER_POOL = """
mutation DeleteNumberPool(
    $id: String!,
  ) {
  CoreNumberPoolDelete(
    data: {
      id: $id,
    }
  ) {
    ok
  }
}
"""


QUERY_NUMBER_POOL = """
query NumberPool(
    $id: ID!,
  ) {
  CoreNumberPool(
    ids: [$id]
  ) {
    count
  }
}
"""


CREATE_NUMBER_POOL_WITH_BOUNDS = """
mutation CreateNumberPool($data: CoreNumberPoolCreateInput!) {
  CoreNumberPoolCreate(data: $data) {
    ok
    object { id start_range { value } end_range { value } ranges { count } }
  }
}
"""


CREATE_RANGE = """
mutation CreateRange($pool_id: String!, $start: BigInt, $end: BigInt, $weight: BigInt) {
    CoreNumberPoolRangeCreate(data: {
        start: { value: $start }
        end: { value: $end }
        allocation_weight: { value: $weight }
        pool: { peer: { id: $pool_id } }
    }) {
        ok
        object {
            id
            start { value }
            end { value }
            allocation_weight { value }
        }
    }
}
"""


UPDATE_RANGE = """
mutation UpdateRange($range_id: String!, $start: BigInt, $end: BigInt) {
    CoreNumberPoolRangeUpdate(data: { id: $range_id, start: { value: $start }, end: { value: $end } }) {
        ok
    }
}
"""


UPSERT_RANGE = """
mutation UpsertRange($range_id: String!, $pool_id: String!, $start: BigInt!, $end: BigInt!) {
    CoreNumberPoolRangeUpsert(data: {
        id: $range_id
        start: { value: $start }
        end: { value: $end }
        pool: { peer: { id: $pool_id } }
    }) {
        ok
    }
}
"""


UPSERT_NEW_RANGE = """
mutation UpsertNewRange($pool_id: String!, $start: BigInt!, $end: BigInt!) {
    CoreNumberPoolRangeUpsert(
        data: { start: { value: $start }, end: { value: $end }, pool: { peer: { id: $pool_id } } }
    ) {
        ok
    }
}
"""


DELETE_RANGE = """
mutation DeleteRange($range_id: String!) {
    CoreNumberPoolRangeDelete(data: { id: $range_id }) {
        ok
    }
}
"""


UPDATE_POOL_SHORTHAND = """
mutation UpdatePoolShorthand($pool_id: String!, $start: BigInt, $end: BigInt) {
    CoreNumberPoolUpdate(data: { id: $pool_id, start_range: { value: $start }, end_range: { value: $end } }) {
        ok
    }
}
"""


UPDATE_POOL_RANGES = """
mutation UpdatePoolRanges($pool_id: String!, $ranges: [NumberPoolRangeInput!]) {
    CoreNumberPoolUpdate(data: { id: $pool_id, ranges: { peers: $ranges } }) {
        ok
    }
}
"""


@dataclass
class BoundsCase:
    name: str
    bounds: dict[str, Any]


NULL_RANGES_REFUSAL = "A relationship input cannot be null. To remove peers, use `peer: null` or `peers: []` at ranges"


@dataclass
class InvalidRangesCase:
    name: str
    ranges: dict[str, list[dict[str, Any] | None]]
    expected_error: str


INVALID_RANGES_CASES: list[InvalidRangesCase] = [
    InvalidRangesCase(
        name="overlapping",
        ranges={"peers": [{"start": 5, "end": 15}, {"start": 1, "end": 10}]},
        expected_error="Range 1 - 10 overlaps 5 - 15 (ranges[0])",
    ),
    InvalidRangesCase(
        name="null_entry",
        ranges={"peers": [{"start": 1, "end": 10}, None]},
        expected_error="Variable '$data' got invalid value None at 'data.ranges.peers[1]';"
        " Expected non-nullable type 'NumberPoolRangeInput!' not to be None.",
    ),
    InvalidRangesCase(
        name="backwards",
        ranges={"peers": [{"start": 30, "end": 20}]},
        expected_error="Range end (20) cannot be lower than start (30)",
    ),
    InvalidRangesCase(
        name="outside_the_supported_numbers",
        ranges={"peers": [{"start": 700, "end": 9223372036854775808, "allocation_weight": 9223372036854775808}]},
        expected_error=(
            "Range 700 - 9223372036854775808 has end 9223372036854775808 "
            "outside the supported numbers (-9223372036854775807 to 9223372036854775807); "
            "Range 700 - 9223372036854775808 has allocation_weight 9223372036854775808 "
            "outside the supported numbers (-9223372036854775807 to 9223372036854775807)"
        ),
    ),
]


@dataclass
class RangesWithBoundsCase:
    name: str
    ranges: dict[str, list[dict[str, Any]]] | None
    expected_error: str = SHORTHAND_WITH_RANGES


RANGES_WITH_BOUNDS_CASES: list[RangesWithBoundsCase] = [
    RangesWithBoundsCase(name="valid_ranges", ranges={"peers": [{"start": 10, "end": 20}]}),
    RangesWithBoundsCase(name="empty_ranges", ranges={"peers": []}),
    RangesWithBoundsCase(
        name="overlapping_ranges", ranges={"peers": [{"start": 5, "end": 15}, {"start": 1, "end": 10}]}
    ),
    RangesWithBoundsCase(name="null_ranges", ranges=None, expected_error=NULL_RANGES_REFUSAL),
]


def bounds_input(start: int | None, end: int | None) -> dict[str, Any]:
    return {"start_range": {"value": start}, "end_range": {"value": end}}


def ticket_pool_input(name: str, bounds: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": {"value": name},
        "node": {"value": "TestingTicket"},
        "node_attribute": {"value": "ticket_id"},
    } | bounds


async def execute(
    db: InfrahubDatabase,
    branch: Branch,
    source: str,
    variables: dict[str, Any],
    account_session: AccountSession | None = None,
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=account_session)
    return await graphql(
        schema=gql_params.schema,
        source=source,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )


async def execute_in_own_session(
    db: InfrahubDatabase, branch: Branch, source: str, variables: dict[str, Any]
) -> ExecutionResult:
    """Run the query on a session of its own, so it can race other queries of the same test."""
    async with db.start_session() as session_db:
        return await execute(db=session_db, branch=branch, source=source, variables=variables)


async def create_pool(db: InfrahubDatabase, branch: Branch, name: str, bounds: dict[str, Any]) -> str:
    result = await execute(
        db=db,
        branch=branch,
        source=CREATE_NUMBER_POOL_WITH_BOUNDS,
        variables={"data": ticket_pool_input(name=name, bounds=bounds)},
    )
    assert not result.errors
    assert result.data
    return result.data["CoreNumberPoolCreate"]["object"]["id"]


async def range_bounds(db: InfrahubDatabase, pool_id: str) -> list[tuple[int | None, int | None]]:
    ranges = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
    return [(pool_range.start.value, pool_range.end.value) for pool_range in ranges]


async def range_details(db: InfrahubDatabase, pool_id: str) -> list[tuple[str, int | None, int | None, int | None]]:
    ranges = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
    return [
        (pool_range.get_id(), pool_range.start.value, pool_range.end.value, pool_range.allocation_weight.value)
        for pool_range in ranges
    ]


async def load_pool(db: InfrahubDatabase, pool_id: str) -> Node:
    return await NodeManager.get_one(db=db, id=pool_id, kind=InfrahubKind.NUMBERPOOL, raise_on_error=True)


async def shorthand(db: InfrahubDatabase, pool_id: str) -> tuple[int | None, int | None]:
    pool = await load_pool(db=db, pool_id=pool_id)
    return pool.start_range.value, pool.end_range.value
