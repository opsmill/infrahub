import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub import lock
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.node.lock_utils import RESOURCE_POOL_LOCK_NAMESPACE
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.database import InfrahubDatabase
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.number_pool_shorthand import NumberPoolShorthandMirror
from tests.helpers.number_pool import add_pool_range

from .helpers import (
    INVALID_RANGES_CASES,
    NULL_RANGES_REFUSAL,
    RANGES_WITH_BOUNDS_CASES,
    InvalidRangesCase,
    RangesWithBoundsCase,
    bounds_input,
    create_pool,
    execute,
    load_pool,
    range_bounds,
    range_details,
    shorthand,
    ticket_pool_input,
)


@dataclass
class ClearedBoundCase:
    name: str
    bounds: dict[str, Any]
    expected_range: tuple[int | None, int | None]


CLEARED_BOUND_CASES = [
    ClearedBoundCase(name="start_null", bounds={"start_range": {"value": None}}, expected_range=(None, 20)),
    ClearedBoundCase(name="end_null", bounds={"end_range": {"value": None}}, expected_range=(10, None)),
    ClearedBoundCase(
        name="both_null",
        bounds={"start_range": {"value": None}, "end_range": {"value": None}},
        expected_range=(None, None),
    ),
]


RENAME_NUMBER_POOL = """
mutation RenameNumberPool($id: String!, $name: String!) {
  CoreNumberPoolUpdate(data: {id: $id, name: {value: $name}}) {
    ok
    object { name { value } }
  }
}
"""


UPDATE_NUMBER_POOL_BOUND = """
mutation UpdateNumberPool($data: CoreNumberPoolUpdateInput!) {
  CoreNumberPoolUpdate(data: $data) {
    ok
    object { ranges { edges { node { start { value } end { value } } } } }
  }
}
"""


UPSERT_NUMBER_POOL = """
mutation UpsertNumberPool($data: CoreNumberPoolUpsertInput!) {
  CoreNumberPoolUpsert(data: $data) {
    ok
    object { id start_range { value } end_range { value } }
  }
}
"""


UPDATE_NUMBER_POOL_START = """
mutation UpdateNumberPool($data: CoreNumberPoolUpdateInput!) {
  CoreNumberPoolUpdate(data: $data) {
    ok
    object { start_range { value } end_range { value } }
  }
}
"""


@dataclass
class RedeclaredWeightCase:
    name: str
    declared_ranges: list[dict[str, int | None]]
    expected_ranges: list[tuple[int, int, int | None]]
    keeps_the_stored_range: bool = True


REDECLARED_WEIGHT_CASES: list[RedeclaredWeightCase] = [
    RedeclaredWeightCase(
        name="weight_left_out_keeps_it",
        declared_ranges=[{"start": 10, "end": 20}, {"start": 30, "end": 40}],
        expected_ranges=[(10, 20, 4), (30, 40, None)],
    ),
    RedeclaredWeightCase(
        name="null_weight_clears_it",
        declared_ranges=[{"start": 10, "end": 20, "allocation_weight": None}, {"start": 30, "end": 40}],
        expected_ranges=[(10, 20, None), (30, 40, None)],
    ),
    RedeclaredWeightCase(
        name="new_weight_replaces_it",
        declared_ranges=[{"start": 10, "end": 20, "allocation_weight": 7}],
        expected_ranges=[(10, 20, 7)],
    ),
    RedeclaredWeightCase(
        name="weight_left_out_on_new_bounds_drops_it",
        declared_ranges=[{"start": 15, "end": 25}],
        expected_ranges=[(15, 25, None)],
        keeps_the_stored_range=False,
    ),
]


class TestNumberPoolUpdate:
    """Bounds validation on pool update.

    The schema is loaded once for the class; every test creates pools under names of its own.
    """

    async def test_update_untouched_bounds_are_not_validated(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        """An update that leaves the bounds alone succeeds whatever the pool holds in them."""
        pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
        await pool.new(db=db, name="bound-less", node="TestingTicket", node_attribute="ticket_id")
        await pool.save(db=db)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=RENAME_NUMBER_POOL,
            variables={"id": pool.get_id(), "name": "bound-less-renamed"},
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["object"]["name"]["value"] == "bound-less-renamed"
        assert await shorthand(db=db, pool_id=pool.get_id()) == (None, None)

    @pytest.mark.parametrize("case", CLEARED_BOUND_CASES, ids=lambda case: case.name)
    async def test_update_clearing_a_bound_opens_the_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: ClearedBoundCase,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name=f"clearing-pool-{case.name}",
            bounds=bounds_input(start=10, end=20),
        )
        (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id} | case.bounds},
        )

        assert not result.errors
        assert await shorthand(db=db, pool_id=pool_id) == case.expected_range
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), *case.expected_range, None)]

    async def test_one_bound_written_on_a_pool_created_without_bounds_keeps_the_other_open(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(db=db, branch=default_branch_scope_class, name="open-pool-narrowed", bounds={})
        (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id, "start_range": {"value": 100}}},
        )

        assert not result.errors
        assert await shorthand(db=db, pool_id=pool_id) == (100, None)
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), 100, None, None)]

    async def test_bounds_written_on_a_pool_with_one_range_rewrite_it_in_place(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="rewrite-pool",
            bounds=bounds_input(start=10, end=20),
        )
        (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)
        pool_range.allocation_weight.value = 7
        await pool_range.save(db=db)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id} | bounds_input(start=15, end=30)},
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["object"]["ranges"]["edges"] == [
            {"node": {"start": {"value": 15}, "end": {"value": 30}}}
        ]
        assert await shorthand(db=db, pool_id=pool_id) == (15, 30)
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), 15, 30, 7)]

    async def test_one_bound_written_on_a_pool_with_one_range_keeps_the_other(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="one-bound-pool",
            bounds=bounds_input(start=10, end=20),
        )
        (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id, "end_range": {"value": 25}}},
        )

        assert not result.errors
        assert await shorthand(db=db, pool_id=pool_id) == (10, 25)
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), 10, 25, None)]

    async def test_bounds_written_on_a_pool_without_range_create_it(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db, branch=default_branch_scope_class, name="grown-pool", bounds={"ranges": {"peers": []}}
        )

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id} | bounds_input(start=5, end=9)},
        )

        assert not result.errors
        assert await shorthand(db=db, pool_id=pool_id) == (5, 9)
        assert await range_bounds(db=db, pool_id=pool_id) == [(5, 9)]

    async def test_one_bound_written_on_a_pool_without_range_creates_an_open_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db, branch=default_branch_scope_class, name="half-bound-pool", bounds={"ranges": {"peers": []}}
        )

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id, "start_range": {"value": 5}}},
        )

        assert not result.errors
        assert await shorthand(db=db, pool_id=pool_id) == (5, None)
        assert await range_bounds(db=db, pool_id=pool_id) == [(5, None)]

    async def test_bounds_written_on_a_pool_with_several_ranges_are_refused_listing_them(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db, branch=default_branch_scope_class, name="multi-range-pool", bounds={"ranges": {"peers": []}}
        )
        pool = await load_pool(db=db, pool_id=pool_id)
        high = await add_pool_range(db=db, pool=pool, start=205, end=300)
        low = await add_pool_range(db=db, pool=pool, start=100, end=200)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id} | bounds_input(start=1, end=50)},
        )

        assert [error.message for error in result.errors or []] == [
            "start_range/end_range apply to a pool holding at most one range; this pool holds: "
            f"100 - 200 ({low.get_id()}), 205 - 300 ({high.get_id()}). Edit the ranges instead."
        ]
        assert await shorthand(db=db, pool_id=pool_id) == (None, None)
        assert await range_bounds(db=db, pool_id=pool_id) == [(100, 200), (205, 300)]

    @pytest.mark.parametrize("case", RANGES_WITH_BOUNDS_CASES, ids=lambda case: case.name)
    async def test_update_refuses_bounds_combined_with_ranges(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: RangesWithBoundsCase,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name=f"both-spellings-update-pool-{case.name}",
            bounds=bounds_input(start=10, end=20),
        )
        ranges_before = await range_details(db=db, pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id} | bounds_input(start=1, end=50) | {"ranges": case.ranges}},
        )

        assert [error.message for error in result.errors or []] == [case.expected_error]
        assert await shorthand(db=db, pool_id=pool_id) == (10, 20)
        assert await range_details(db=db, pool_id=pool_id) == ranges_before

    async def test_update_with_ranges_alone_is_accepted(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="ranges-only-update-pool",
            bounds=bounds_input(start=10, end=20),
        )
        (pool_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id, "ranges": {"peers": [{"start": 10, "end": 20}]}}},
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["ok"]
        assert await shorthand(db=db, pool_id=pool_id) == (10, 20)
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), 10, 20, None)]

    async def test_one_bound_written_while_the_range_changes_keeps_its_new_other_bound(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="racing-bound-pool",
            bounds=bounds_input(start=10, end=20),
        )
        repository = NumberPoolRepository(db=db)
        (pool_range,) = await repository.get_ranges(pool_id=pool_id)
        pool_lock = lock.registry.get(name=pool_id, namespace=RESOURCE_POOL_LOCK_NAMESPACE)

        update = asyncio.create_task(
            execute(
                db=db,
                branch=default_branch_scope_class,
                source=UPDATE_NUMBER_POOL_START,
                variables={"data": {"id": pool_id, "start_range": {"value": 5}}},
            )
        )
        async with pool_lock, asyncio.timeout(30):
            while not pool_lock.local._waiters:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
            await repository.save_range_bounds(pool_range=pool_range, start=12, end=22)
            pool = await load_pool(db=db, pool_id=pool_id)
            await NumberPoolShorthandMirror(repository=repository).sync(pool=pool)
        result = await update

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["object"]["start_range"] == {"value": 5}
        assert result.data["CoreNumberPoolUpdate"]["object"]["end_range"] == {"value": 22}
        assert await shorthand(db=db, pool_id=pool_id) == (5, 22)
        assert await range_details(db=db, pool_id=pool_id) == [(pool_range.get_id(), 5, 22, None)]

    async def test_update_with_ranges_replaces_the_pool_ranges_keeping_the_matching_one(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="replace-ranges-pool",
            bounds=bounds_input(start=10, end=20),
        )
        (kept,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_START,
            variables={
                "data": {
                    "id": pool_id,
                    "ranges": {"peers": [{"start": 30, "end": 40}, {"start": 10, "end": 20, "allocation_weight": 4}]},
                }
            },
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["object"] == {
            "start_range": {"value": None},
            "end_range": {"value": None},
        }
        stored = await range_details(db=db, pool_id=pool_id)
        assert stored[0] == (kept.get_id(), 10, 20, 4)
        assert stored[1][1:] == (30, 40, None)
        assert await shorthand(db=db, pool_id=pool_id) == (None, None)

    @pytest.mark.parametrize("case", REDECLARED_WEIGHT_CASES, ids=lambda case: case.name)
    async def test_update_with_ranges_sets_the_weight_of_a_redeclared_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: RedeclaredWeightCase,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name=f"redeclared-weight-pool-{case.name}",
            bounds={"ranges": {"peers": [{"start": 10, "end": 20, "allocation_weight": 4}]}},
        )
        (stored_range,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_BOUND,
            variables={"data": {"id": pool_id, "ranges": {"peers": case.declared_ranges}}},
        )

        assert not result.errors
        stored = await range_details(db=db, pool_id=pool_id)
        assert [details[1:] for details in stored] == case.expected_ranges
        assert (stored[0][0] == stored_range.get_id()) is case.keeps_the_stored_range

    async def test_update_down_to_one_range_mirrors_it_into_the_shorthand(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="down-to-one-range-pool",
            bounds={"ranges": {"peers": [{"start": 1, "end": 10}, {"start": 20, "end": 30}]}},
        )
        replaced_ids = {item.get_id() for item in await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)}

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_START,
            variables={"data": {"id": pool_id, "ranges": {"peers": [{"start": 50, "end": 60}]}}},
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpdate"]["object"] == {
            "start_range": {"value": 50},
            "end_range": {"value": 60},
        }
        ((range_id, *bounds),) = await range_details(db=db, pool_id=pool_id)
        assert bounds == [50, 60, None]
        assert range_id not in replaced_ids
        assert await shorthand(db=db, pool_id=pool_id) == (50, 60)

    async def test_update_with_empty_ranges_removes_every_range(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="emptied-ranges-pool",
            bounds=bounds_input(start=10, end=20),
        )

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_START,
            variables={"data": {"id": pool_id, "ranges": {"peers": []}}},
        )

        assert not result.errors
        assert await range_details(db=db, pool_id=pool_id) == []
        assert await shorthand(db=db, pool_id=pool_id) == (None, None)

    @pytest.mark.parametrize("case", INVALID_RANGES_CASES, ids=lambda case: case.name)
    async def test_update_with_invalid_ranges_is_refused_and_leaves_the_pool_untouched(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
        case: InvalidRangesCase,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name=f"invalid-ranges-update-pool-{case.name}",
            bounds=bounds_input(start=10, end=20),
        )
        ranges_before = await range_details(db=db, pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_START,
            variables={"data": {"id": pool_id, "ranges": case.ranges}},
        )

        assert [error.message for error in result.errors or []] == [case.expected_error]
        assert await range_details(db=db, pool_id=pool_id) == ranges_before
        assert await shorthand(db=db, pool_id=pool_id) == (10, 20)

    async def test_upsert_of_a_new_pool_creates_its_ranges(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPSERT_NUMBER_POOL,
            variables={
                "data": ticket_pool_input(
                    name="upserted-new-pool",
                    bounds={
                        "ranges": {"peers": [{"start": 1, "end": 10, "allocation_weight": 2}, {"start": 20, "end": 30}]}
                    },
                )
            },
        )

        assert not result.errors
        assert result.data
        upserted = result.data["CoreNumberPoolUpsert"]["object"]
        assert (upserted["start_range"]["value"], upserted["end_range"]["value"]) == (None, None)
        assert [item[1:] for item in await range_details(db=db, pool_id=upserted["id"])] == [
            (1, 10, 2),
            (20, 30, None),
        ]

    async def test_upsert_of_an_existing_pool_replaces_its_ranges(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="upserted-existing-pool",
            bounds=bounds_input(start=10, end=20),
        )
        (kept,) = await NumberPoolRepository(db=db).get_ranges(pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPSERT_NUMBER_POOL,
            variables={
                "data": ticket_pool_input(
                    name="upserted-existing-pool",
                    bounds={
                        "hfid": ["upserted-existing-pool"],
                        "ranges": {"peers": [{"start": 10, "end": 20}, {"start": 40, "end": 50}]},
                    },
                )
            },
        )

        assert not result.errors
        assert result.data
        assert result.data["CoreNumberPoolUpsert"]["object"]["id"] == pool_id
        stored = await range_details(db=db, pool_id=pool_id)
        assert stored[0] == (kept.get_id(), 10, 20, None)
        assert stored[1][1:] == (40, 50, None)
        assert await shorthand(db=db, pool_id=pool_id) == (None, None)

    async def test_update_with_null_ranges_is_refused_and_leaves_the_pool_untouched(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        loaded_shared_number_ticket_schema_scope_class: None,
    ) -> None:
        pool_id = await create_pool(
            db=db,
            branch=default_branch_scope_class,
            name="null-ranges-update-pool",
            bounds=bounds_input(start=10, end=20),
        )
        ranges_before = await range_details(db=db, pool_id=pool_id)

        result = await execute(
            db=db,
            branch=default_branch_scope_class,
            source=UPDATE_NUMBER_POOL_START,
            variables={"data": {"id": pool_id, "name": {"value": "null-ranges-update-pool-renamed"}, "ranges": None}},
        )

        assert [error.message for error in result.errors or []] == [NULL_RANGES_REFUSAL]
        assert (await load_pool(db=db, pool_id=pool_id)).name.value == "null-ranges-update-pool"
        assert await range_details(db=db, pool_id=pool_id) == ranges_before
        assert await shorthand(db=db, pool_id=pool_id) == (10, 20)
