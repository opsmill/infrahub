import sys
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.constants import GLOBAL_BRANCH_NAME, SYSTEM_USER_ID, InfrahubKind
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.data_check_synchronizer import DiffDataCheckSynchronizer
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.protocols import CoreNumberPool as CoreNumberPoolProtocol
from infrahub.core.query.node import NodeCreateAllQuery
from infrahub.core.query.resource_manager import (
    HeldNumber,
    NumberPoolChangeReserved,
    NumberPoolGetAllocated,
    NumberPoolGetFree,
    NumberPoolGetHeldOutsideRanges,
    NumberPoolGetReserved,
    NumberPoolGetTrackingPool,
    NumberPoolGetUsed,
    NumberPoolReleaseReserved,
    NumberPoolSetReserved,
)
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.core.schema.attribute_parameters import NumberPoolParameters
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.registry import get_component_registry
from infrahub.pools.number_pool_locker import NumberPoolLock
from infrahub.pools.number_pool_repository import NumberPoolRepository
from infrahub.pools.schema_number_pool_synchronizer import SchemaNumberPoolSynchronizer
from infrahub.pools.schema_number_pool_upserter import SchemaNumberPoolUpserter
from infrahub.pools.scoped_number_pool_reader import ScopedNumberPoolReader
from tests.helpers.agnostic_edges import attribute_global_edges
from tests.helpers.db_query_counter import CountingInfrahubDatabase

REQUEST = NodeSchema(
    name="Request",
    namespace="Test",
    label="Request",
    attributes=[
        AttributeSchema(name="title", kind="Text", unique=False, optional=False),
        AttributeSchema(
            name="number",
            kind="NumberPool",
            optional=False,
            read_only=True,
            unique=True,
            parameters=NumberPoolParameters(start_range=1, end_range=sys.maxsize),
        ),
    ],
)

INCIDENT = NodeSchema(
    name="Incident",
    namespace="Test",
    label="Incident",
    attributes=[
        AttributeSchema(name="title", kind="Text", unique=False, optional=False),
        AttributeSchema(
            name="number",
            kind="NumberPool",
            optional=False,
            read_only=True,
            unique=True,
            parameters=NumberPoolParameters(start_range=1, end_range=sys.maxsize),
        ),
    ],
)


@pytest.fixture
async def register_test_schema(default_branch: Branch, register_core_models_schema: SchemaBranch) -> SchemaBranch:
    return do_register_test_schema(branch=default_branch)


def do_register_test_schema(branch: Branch) -> SchemaBranch:
    registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool

    schema = SchemaRoot(
        version="1.0",
        nodes=[REQUEST, INCIDENT],
    )
    schema_branch = registry.schema.register_schema(schema=schema, branch=branch.name)
    branch.update_schema_hash()

    return schema_branch


@pytest.fixture
async def run_number_pool_validation(db: InfrahubDatabase) -> None:
    await do_run_number_pool_validation(db=db)


async def do_run_number_pool_validation(db: InfrahubDatabase) -> None:
    upserter = SchemaNumberPoolUpserter(db=db, schema_manager=registry.schema, range_store_factory=NumberPoolRepository)
    snps = SchemaNumberPoolSynchronizer(
        db=db,
        scope_reader=ScopedNumberPoolReader(db=db),
        pool_locker=NumberPoolLock(db=db),
        schema_manager=registry.schema,
        upserter=upserter,
        range_store_factory=NumberPoolRepository,
    )
    await snps.run()


async def create_objects(db: InfrahubDatabase, schema: NodeSchema, branch: str, start: int, end: int) -> list[Node]:
    """Helper function to create incidents."""
    nodes = []
    for idx in range(start, end + 1):
        incident = await Node.init(db=db, schema=schema, branch=branch)
        await incident.new(db=db, title=f"{schema.name} #{idx}")
        await incident.save(db=db)
        nodes.append(incident)
    return nodes


def whole_pool_ranges(pool: CoreNumberPoolProtocol) -> list[list[int]]:
    return [[pool.get_attribute("start_range").value, pool.get_attribute("end_range").value]]


async def get_used_numbers_in_pool(db: InfrahubDatabase, pool: CoreNumberPoolProtocol, branch: Branch) -> list[int]:
    """Helper function to get used numbers in a pool."""
    query = await NumberPoolGetUsed.init(
        db=db, branch=branch, pool=pool, ranges=whole_pool_ranges(pool), branch_agnostic=True
    )
    await query.execute(db=db)
    return sorted([result.value for result in query.iter_results()])


async def get_reservations(db: InfrahubDatabase, pool: CoreNumberPoolProtocol, branch: Branch) -> dict[str, int]:
    query1 = await NumberPoolGetReserved.init(db=db, pool_id=pool.get_id(), branch=branch)
    await query1.execute(db=db)
    return {item.identifier: item.value for item in query1.get_data()}


async def get_allocated_rows(
    db: InfrahubDatabase, pool: CoreNumberPoolProtocol, branch: Branch
) -> list[tuple[int, str]]:
    query = await NumberPoolGetAllocated.init(db=db, pool=pool, ranges=whole_pool_ranges(pool), branch=branch)
    await query.execute(db=db)
    return [(result.value, result.branch) for result in query.get_data()]


async def get_number_attribute_id(db: InfrahubDatabase, node_id: str, branch: Branch) -> str:
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch)
    assert node is not None
    attribute_id = node.get_attribute("number").id
    assert attribute_id is not None
    return attribute_id


async def get_tracking_pool_id(db: InfrahubDatabase, attribute_id: str) -> str | None:
    query = await NumberPoolGetTrackingPool.init(db=db, attribute_id=attribute_id)
    await query.execute(db=db)
    return query.get_pool_id()


async def detach(db: InfrahubDatabase, node_id: str, branch: Branch) -> None:
    """End the live IS_RESERVED edge on the node's `number` attribute, as a write sending `from_pool: null` does."""
    attribute_id = await get_number_attribute_id(db=db, node_id=node_id, branch=branch)
    query = await NumberPoolReleaseReserved.init(db=db, attribute_id=attribute_id)
    await query.execute(db=db)


class TestNumberPoolGetUsed:
    async def test_NumberPoolGetUsed(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        request_schema = registry.schema.get_node_schema(name=REQUEST.kind, branch=default_branch)

        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        await create_objects(db=db, schema=request_schema, branch=default_branch.name, start=1, end=6)

        # Identify the NumberPool for each model
        pools: list[CoreNumberPool] = await NodeManager.query(
            db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch
        )
        assert len(pools) == 2
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        # Validate that the incident NumberPool has 3 used values
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 2, 3]

        # Create a new branch and add more incidents
        # Ensure the query returns all used numbers across branches
        branch2 = await create_branch(db=db, branch_name="branch2")
        await create_objects(db=db, schema=incident_schema, branch=branch2.name, start=4, end=7)

        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 2, 3, 4, 5, 6, 7]

        # Delete the branch and validate that the numbers allocated previously are available
        await BranchDataDeleter(
            db=db,
            batch_size=5,
            schema_change_records=build_schema_change_repository(db=db),
            template_fingerprint_deleter=TemplateFingerprintRepository(db=db),
        ).delete(branch=branch2)
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 2, 3]

        # Create a new branch and add more incidents
        # to ensure the query returns all used numbers across branches
        branch3 = await create_branch(db=db, branch_name="branch3")
        await create_objects(db=db, schema=incident_schema, branch=branch3.name, start=11, end=13)
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 2, 3, 4, 5, 6]

        # Delete the branch and validate that the numbers allocated previously are available
        await BranchDataDeleter(
            db=db,
            batch_size=5,
            schema_change_records=build_schema_change_repository(db=db),
            template_fingerprint_deleter=TemplateFingerprintRepository(db=db),
        ).delete(branch=branch3)
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 2, 3]

        # Delete nodes in main and ensure the numbers are reallocated
        await incidents[1].delete(db=db)
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [1, 3]


class TestNumberPoolGetAllocated:
    async def test_NumberPoolGetAllocated_returns_identifier(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Test that NumberPoolGetAllocated returns the identifier (node UUID) from the IS_RESERVED relationship."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPool] = await NodeManager.query(
            db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        query = await NumberPoolGetAllocated.init(
            db=db,
            pool=incident_pool,
            ranges=whole_pool_ranges(incident_pool),
            branch=default_branch,
        )

        # Act
        await query.execute(db=db)
        results = query.get_data()

        assert len(results) == 3
        # Build a lookup by allocated value
        results_by_value = {r.value: r for r in results}

        # Each allocated result should have the identifier set to the node UUID
        for idx, incident in enumerate(incidents, start=1):
            result = results_by_value[idx]
            assert result.identifier == incident.get_id()

    async def test_NumberPoolGetAllocated_excludes_deleted(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """When a node is deleted on main branch which is the only branch having this allocated value,.

        NumberPoolGetAllocated should not return it.

        """
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPool] = await NodeManager.query(
            db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        incident2 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=default_branch)
        await incident2.delete(db=db)

        query = await NumberPoolGetAllocated.init(
            db=db,
            pool=incident_pool,
            ranges=whole_pool_ranges(incident_pool),
            branch=default_branch,
        )
        await query.execute(db=db)
        results = query.get_data()

        allocated_values = sorted([r.value for r in results])
        assert allocated_values == [1, 3], (
            f"Expected deleted allocation (value=2) to be excluded on branch, got {allocated_values}"
        )

    async def test_NumberPoolGetAllocated_includes_allocation_active_on_other_branch(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """When a node created on main is deleted on a branch, NumberPoolGetAllocated still returns it."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPool] = await NodeManager.query(
            db=db, schema=InfrahubKind.NUMBERPOOL, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        # Create a branch and delete incident #2 on that branch
        branch2 = await create_branch(db=db, branch_name="branch2")
        incident2 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=branch2)
        await incident2.delete(db=db)

        # Query on branch2 — the allocation is still active on main, so it should appear
        query = await NumberPoolGetAllocated.init(
            db=db, pool=incident_pool, ranges=whole_pool_ranges(incident_pool), branch=branch2
        )
        await query.execute(db=db)
        results = query.get_data()

        main = default_branch.name
        assert [(r.value, r.branch) for r in results] == [
            (1, branch2.name),
            (1, main),
            (2, main),
            (3, branch2.name),
            (3, main),
        ], "value 2 stays allocated on main, and branch2, which deleted the object, does not hold it"

    async def test_source_cleared_on_a_branch_neither_detaches_nor_prevents_a_detach(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """What a pool accounts for is its own IS_RESERVED edge, not the source stored on the attribute."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        br1 = await create_branch(db=db, branch_name="br1")
        incident2 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=br1)
        incident2.get_attribute("number").clear_source()
        await incident2.save(db=db)

        main = default_branch.name
        for branch in (br1, default_branch):
            assert await get_allocated_rows(db=db, pool=incident_pool, branch=branch) == [
                (1, br1.name),
                (1, main),
                (2, br1.name),
                (2, main),
                (3, br1.name),
                (3, main),
            ], f"Expected every allocation read on {branch.name}"

        await detach(db=db, node_id=incidents[1].get_id(), branch=br1)

        for branch in (br1, default_branch):
            assert await get_allocated_rows(db=db, pool=incident_pool, branch=branch) == [
                (1, br1.name),
                (1, main),
                (3, br1.name),
                (3, main),
            ]

    async def test_source_cleared_on_the_allocating_branch_neither_detaches_nor_prevents_a_detach(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Clearing the source where the number was allocated does not release it; ending the IS_RESERVED edge does."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        incident2 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=default_branch)
        incident2.get_attribute("number").clear_source()
        await incident2.save(db=db)

        main = default_branch.name
        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, main),
            (2, main),
            (3, main),
        ], "Expected value=2 to stay allocated"

        await detach(db=db, node_id=incidents[1].get_id(), branch=default_branch)

        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [(1, main), (3, main)]

    async def test_source_cleared_on_two_branches_neither_detaches_nor_prevents_a_detach(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Clearing the source on a branch and then on main does not release the number; ending the IS_RESERVED edge does."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        br1 = await create_branch(db=db, branch_name="br1")

        incident2_on_br1 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=br1)
        incident2_on_br1.get_attribute("number").clear_source()
        await incident2_on_br1.save(db=db)

        incident2_on_main = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=default_branch)
        incident2_on_main.get_attribute("number").clear_source()
        await incident2_on_main.save(db=db)

        main = default_branch.name
        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, br1.name),
            (1, main),
            (2, br1.name),
            (2, main),
            (3, br1.name),
            (3, main),
        ], "Expected value=2 to stay allocated"

        await detach(db=db, node_id=incidents[1].get_id(), branch=default_branch)

        for branch in (br1, default_branch):
            assert await get_allocated_rows(db=db, pool=incident_pool, branch=branch) == [
                (1, br1.name),
                (1, main),
                (3, br1.name),
                (3, main),
            ]

    async def test_source_reassigned_to_the_pool_on_a_branch_neither_detaches_nor_prevents_a_detach(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Clearing and restoring the source leaves one IS_RESERVED edge, which a detach still ends."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        br1 = await create_branch(db=db, branch_name="br1")
        incident2_on_br1 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=br1)
        incident2_on_br1.get_attribute("number").clear_source()
        await incident2_on_br1.save(db=db)

        incident2_on_br1 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=br1)
        incident2_on_br1.get_attribute("number").set_source(incident_pool.get_id())
        await incident2_on_br1.save(db=db)

        incident2_on_main = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=default_branch)
        incident2_on_main.get_attribute("number").clear_source()
        await incident2_on_main.save(db=db)

        query = await NumberPoolGetAllocated.init(
            db=db, pool=incident_pool, ranges=whole_pool_ranges(incident_pool), branch=br1
        )
        await query.execute(db=db)

        main = default_branch.name
        assert [(r.value, r.branch) for r in query.get_data()] == [
            (1, br1.name),
            (1, main),
            (2, br1.name),
            (2, main),
            (3, br1.name),
            (3, main),
        ], "an allocation is reported once per branch holding it, whatever the source"

        await detach(db=db, node_id=incidents[1].get_id(), branch=br1)

        assert await get_allocated_rows(db=db, pool=incident_pool, branch=br1) == [
            (1, br1.name),
            (1, main),
            (3, br1.name),
            (3, main),
        ], "a source naming the pool does not keep a detached number reported"

    async def test_merging_a_cleared_source_neither_detaches_nor_prevents_a_detach(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Merging a branch that cleared the source does not release the number; ending the IS_RESERVED edge does."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        br1 = await create_branch(db=db, branch_name="br1-clear-then-merge")
        incident2_on_br1 = await NodeManager.get_one(db=db, id=incidents[1].get_id(), branch=br1)
        incident2_on_br1.get_attribute("number").clear_source()
        await incident2_on_br1.save(db=db)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=br1)
        diff_coordinator.data_check_synchronizer = AsyncMock(spec=DiffDataCheckSynchronizer)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=br1)
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=br1)
        await diff_merger.merge_graph(at=Timestamp())

        main = default_branch.name
        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, br1.name),
            (1, main),
            (2, br1.name),
            (2, main),
            (3, br1.name),
            (3, main),
        ], "Expected value=2 to stay allocated"

        await detach(db=db, node_id=incidents[1].get_id(), branch=default_branch)

        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, br1.name),
            (1, main),
            (3, br1.name),
            (3, main),
        ]


@dataclass
class InheritedNumbersDataset:
    """The incident pool and the holding objects of the inheriting-branch dataset, by name."""

    default_branch: Branch
    feature: Branch
    pool: CoreNumberPoolProtocol
    names_by_id: dict[str, str]


@dataclass(frozen=True)
class InheritedRowsCase:
    name: str
    branch_name: str | None
    include_inherited_branches: bool
    expected: list[tuple[int, str, str]]


INHERITED_ROWS_CASES = [
    InheritedRowsCase(
        name="every-branch-holding-a-number",
        branch_name=None,
        include_inherited_branches=True,
        expected=[
            (1, "feature", "inherited"),
            (1, "main", "inherited"),
            (2, "feature", "changed-on-main"),
            (3, "main", "changed-on-feature"),
            (4, "main", "created-after-fork"),
            (50, "main", "changed-on-main"),
            (70, "feature", "changed-on-feature"),
        ],
    ),
    InheritedRowsCase(
        name="branch-filter",
        branch_name="feature",
        include_inherited_branches=True,
        expected=[
            (1, "feature", "inherited"),
            (2, "feature", "changed-on-main"),
            (70, "feature", "changed-on-feature"),
        ],
    ),
    InheritedRowsCase(
        name="without-inherited-branches",
        branch_name=None,
        include_inherited_branches=False,
        expected=[
            (1, "main", "inherited"),
            (2, "feature", "changed-on-main"),
            (3, "main", "changed-on-feature"),
            (4, "main", "created-after-fork"),
            (50, "main", "changed-on-main"),
            (70, "feature", "changed-on-feature"),
        ],
    ),
]


class TestNumberPoolGetAllocatedOnInheritingBranches:
    """Every test reads the one dataset of the class and writes nothing.

    On main, `inherited` holds 1, `changed-on-main` holds 2 and `changed-on-feature` holds 3 when `feature` is
    created. Main then changes `changed-on-main` to 50, `feature` changes `changed-on-feature` to 70, and
    `created-after-fork` is created on main and allocated 4.
    """

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> InheritedNumbersDataset:
        main = default_branch_scope_class
        do_register_test_schema(branch=main)
        await do_run_number_pool_validation(db=db)
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=main)
        pools = await NodeManager.query(db=db, schema=CoreNumberPoolProtocol, branch=main)
        pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        inherited, changed_on_main, changed_on_feature = await create_objects(
            db=db, schema=incident_schema, branch=main.name, start=1, end=3
        )
        feature = await create_branch(db=db, branch_name="feature")
        for node_id, branch, number in ((changed_on_main.id, main, 50), (changed_on_feature.id, feature, 70)):
            node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
            node.get_attribute("number").value = number
            await node.save(db=db)
        (created_after_fork,) = await create_objects(db=db, schema=incident_schema, branch=main.name, start=4, end=4)

        assert [
            node.get_attribute("number").value
            for node in (inherited, changed_on_main, changed_on_feature, created_after_fork)
        ] == [1, 2, 3, 4]
        return InheritedNumbersDataset(
            default_branch=main,
            feature=feature,
            pool=pool,
            names_by_id={
                inherited.id: "inherited",
                changed_on_main.id: "changed-on-main",
                changed_on_feature.id: "changed-on-feature",
                created_after_fork.id: "created-after-fork",
            },
        )

    @pytest.mark.parametrize("case", INHERITED_ROWS_CASES, ids=[case.name for case in INHERITED_ROWS_CASES])
    async def test_rows(self, db: InfrahubDatabase, dataset: InheritedNumbersDataset, case: InheritedRowsCase) -> None:
        query = await NumberPoolGetAllocated.init(
            db=db,
            pool=dataset.pool,
            ranges=whole_pool_ranges(dataset.pool),
            branch_name=case.branch_name,
            include_inherited_branches=case.include_inherited_branches,
            branch=dataset.default_branch,
        )

        await query.execute(db=db)

        assert [(row.value, row.branch, dataset.names_by_id[row.id]) for row in query.get_data()] == case.expected
        assert await query.count(db=db) == len(case.expected)


GAPPED_RANGES = [[7, 8], [2, 3]]
"""Two ranges listed heavier first, leaving values below, between and above them uncovered."""


@pytest.fixture
async def incident_pool_holding_one_to_ten(
    db: InfrahubDatabase,
    register_test_schema: SchemaBranch,
    default_branch: Branch,
    run_number_pool_validation: None,
) -> CoreNumberPoolProtocol:
    incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
    await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=10)
    pools = await NodeManager.query(db=db, schema=CoreNumberPoolProtocol, branch=default_branch)
    return next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)


class TestRangeListFiltering:
    async def test_used_and_allocated_values_are_reported_only_inside_the_ranges(
        self, db: InfrahubDatabase, default_branch: Branch, incident_pool_holding_one_to_ten: CoreNumberPoolProtocol
    ) -> None:
        used = await NumberPoolGetUsed.init(
            db=db,
            branch=default_branch,
            pool=incident_pool_holding_one_to_ten,
            ranges=GAPPED_RANGES,
            branch_agnostic=True,
        )
        allocated = await NumberPoolGetAllocated.init(
            db=db,
            branch=default_branch,
            pool=incident_pool_holding_one_to_ten,
            ranges=GAPPED_RANGES,
        )
        for query in (used, allocated):
            await query.execute(db=db)

        assert [result.value for result in used.iter_results()] == [2, 3, 7, 8]
        assert [result.value for result in allocated.get_data()] == [2, 3, 7, 8]


async def live_record_count(db: InfrahubDatabase, node_id: str, attribute_name: str) -> int:
    """How many reservation records the object's attribute carries right now."""
    results = await db.execute_query(
        query="""
        MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: $attribute_name})
        WITH DISTINCT a
        MATCH ()-[e:IS_RESERVED]->(a)
        WHERE e.status = "active" AND e.to IS NULL
        RETURN count(e) AS live
        """,
        params={"node_id": node_id, "attribute_name": attribute_name},
    )
    return int(results[0]["live"])


class TestNumberPoolReleaseReserved:
    async def test_a_release_ends_the_live_edge_of_whichever_pool_tracks_the_attribute(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """A release ends the live IS_RESERVED edge even when a pool other than the allocating one now tracks the attribute."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)
        other_pool = next(pool for pool in pools if pool.get_attribute("node").value == REQUEST.kind)
        moved = incidents[1]
        attribute_id = await get_number_attribute_id(db=db, node_id=moved.get_id(), branch=default_branch)

        move = await NumberPoolSetReserved.init(
            db=db,
            pool_id=other_pool.get_id(),
            identifier=moved.get_id(),
            attribute_id=attribute_id,
            allocated_value=None,
        )
        await move.execute(db=db)
        assert await get_tracking_pool_id(db=db, attribute_id=attribute_id) == other_pool.get_id()
        assert await live_record_count(db=db, node_id=moved.get_id(), attribute_name="number") == 1
        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, default_branch.name),
            (3, default_branch.name),
        ]

        await detach(db=db, node_id=moved.get_id(), branch=default_branch)

        assert await live_record_count(db=db, node_id=moved.get_id(), attribute_name="number") == 0
        assert await get_tracking_pool_id(db=db, attribute_id=attribute_id) is None
        assert await get_allocated_rows(db=db, pool=incident_pool, branch=default_branch) == [
            (1, default_branch.name),
            (3, default_branch.name),
        ]
        reloaded = await NodeManager.get_one(db=db, id=moved.get_id(), branch=default_branch)
        assert reloaded is not None
        assert reloaded.get_attribute("number").value == 2, "a release keeps the number on the object"
        for untouched in (incidents[0], incidents[2]):
            assert await live_record_count(db=db, node_id=untouched.get_id(), attribute_name="number") == 1


class TestSchemaPoolRemoval:
    async def test_a_schema_pool_removed_from_the_schema_ends_every_record_it_holds(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Once no branch declares the NumberPool attribute, the synchronizer deletes the pool and ends its records."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        request_schema = registry.schema.get_node_schema(name=REQUEST.kind, branch=default_branch)
        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        [request] = await create_objects(db=db, schema=request_schema, branch=default_branch.name, start=1, end=1)
        pools: list[CoreNumberPool] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)
        for incident in incidents:
            assert await live_record_count(db=db, node_id=incident.get_id(), attribute_name="number") == 1
        incident_without_pool = INCIDENT.model_copy(deep=True)
        incident_without_pool.get_attribute(name="number").kind = "Number"
        registry.schema.register_schema(schema=SchemaRoot(nodes=[incident_without_pool]), branch=default_branch.name)

        upserter = SchemaNumberPoolUpserter(
            db=db, schema_manager=registry.schema, range_store_factory=NumberPoolRepository
        )
        synchronizer = SchemaNumberPoolSynchronizer(
            db=db,
            scope_reader=ScopedNumberPoolReader(db=db),
            pool_locker=NumberPoolLock(db=db),
            schema_manager=registry.schema,
            upserter=upserter,
            range_store_factory=NumberPoolRepository,
        )
        await synchronizer.run(user_id="pool-deleter")

        assert await NodeManager.get_one(db=db, id=incident_pool.get_id(), branch=default_branch) is None
        for incident, number in zip(incidents, (1, 2, 3), strict=True):
            assert await live_record_count(db=db, node_id=incident.get_id(), attribute_name="number") == 0
            attribute_id = await get_number_attribute_id(db=db, node_id=incident.get_id(), branch=default_branch)
            assert await get_tracking_pool_id(db=db, attribute_id=attribute_id) is None
            [record] = [
                edge
                for edge in await attribute_global_edges(db=db, node_id=incident.get_id(), attribute_name="number")
                if edge.edge_type == "IS_RESERVED"
            ]
            assert (record.status, record.is_open, record.to_user_id) == ("active", False, "pool-deleter")
            reloaded = await NodeManager.get_one(db=db, id=incident.get_id(), branch=default_branch)
            assert reloaded is not None
            assert reloaded.get_attribute("number").value == number, "the removal keeps the number on the object"
        assert await live_record_count(db=db, node_id=request.get_id(), attribute_name="number") == 1, (
            "another pool's record is untouched"
        )


class TestNumberPoolChangeReserved:
    async def test_the_record_names_the_replacement_object_and_is_not_duplicated(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Replacing an object moves the ledger onto the replacement without counting the number twice."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        request_schema = registry.schema.get_node_schema(name=REQUEST.kind, branch=default_branch)

        incidents = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=3)
        await create_objects(db=db, schema=request_schema, branch=default_branch.name, start=1, end=6)
        replaced = incidents[1]

        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        assert len(pools) == 2
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        reservations_before = await get_reservations(db=db, pool=incident_pool, branch=default_branch)
        assert len(reservations_before) == 3
        assert reservations_before[replaced.get_id()] == 2

        replacement_started_at = Timestamp()
        await replaced.delete(db=db)
        replacement = (await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=4, end=4))[
            0
        ]
        assert replacement.get_attribute("number").value == 2, (
            "the replacement takes the number the replaced object released"
        )

        query = await NumberPoolChangeReserved.init(
            db=db,
            existing_node_id=replaced.get_id(),
            new_node_id=replacement.get_id(),
            existing_identifier=replaced.get_id(),
            new_identifier=replacement.get_id(),
            not_closed_before=replacement_started_at,
            branch=default_branch,
        )
        await query.execute(db=db)

        reservations_after = await get_reservations(db=db, pool=incident_pool, branch=default_branch)
        assert replaced.get_id() not in reservations_after, "the replaced object no longer holds the number"
        assert reservations_after[replacement.get_id()] == 2
        assert len(reservations_after) == 3
        assert await live_record_count(db=db, node_id=replacement.get_id(), attribute_name="number") == 1, (
            "a replacement that already holds a record from the pool must not acquire a second one"
        )

    async def test_the_anchors_and_the_identifiers_are_read_independently(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Which attributes are touched comes from the anchors; what the record says comes from the identifiers.

        Driven with identifiers that are not the anchors' uuids, which is the only way to tell the
        two apart. Nothing arranges them that way in production, and nothing should have to.
        """
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        source, target = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=2)

        await db.execute_query(
            query="""
            MATCH (:Node {uuid: $source_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: "number"})
            WITH DISTINCT a
            MATCH ()-[record:IS_RESERVED]->(a)
            WHERE record.to IS NULL
            SET record.identifier = $borrowed
            """,
            params={"source_id": source.get_id(), "borrowed": "borrowed-label"},
        )
        await db.execute_query(
            query="""
            MATCH (:Node {uuid: $target_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: "number"})
            WITH DISTINCT a
            MATCH ()-[record:IS_RESERVED]->(a)
            WHERE record.to IS NULL
            SET record.to = $at
            """,
            params={"target_id": target.get_id(), "at": Timestamp().to_string()},
        )

        query = await NumberPoolChangeReserved.init(
            db=db,
            existing_node_id=source.get_id(),
            new_node_id=target.get_id(),
            existing_identifier="borrowed-label",
            new_identifier="relabelled",
            not_closed_before=Timestamp("2000-01-01"),
            branch=default_branch,
        )
        await query.execute(db=db)

        assert await live_record_count(db=db, node_id=target.get_id(), attribute_name="number") == 1, (
            "the move must write a record on the vertex the new anchor names"
        )
        moved = await reservation_and_value_edges(db=db, node_id=target.get_id(), attribute_name="number")
        assert moved["record"]["identifier"] == "relabelled", (
            "the moved record carries the identifier it was given, not the uuid of the vertex it landed on"
        )
        assert await live_record_count(db=db, node_id=source.get_id(), attribute_name="number") == 1, (
            "the record found through the source anchor stays open for branches that predate the move"
        )
        kept = await reservation_and_value_edges(db=db, node_id=source.get_id(), attribute_name="number")
        assert kept["record"]["identifier"] == "borrowed-label", (
            "the record left behind keeps its own identifier rather than the one the move was given"
        )


async def reservation_and_value_edges(db: InfrahubDatabase, node_id: str, attribute_name: str) -> dict[str, Any]:
    """The live reservation record on the object's attribute, beside the edge carrying its value."""
    results = await db.execute_query(
        query="""
        MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(a:Attribute {name: $attribute_name})
        WITH DISTINCT a
        MATCH (pool)-[record:IS_RESERVED]->(a)-[value:HAS_VALUE]->()
        WHERE record.status = "active" AND record.to IS NULL
        RETURN properties(record) AS record, value.from AS value_from, pool.uuid AS pool_id
        """,
        params={"node_id": node_id, "attribute_name": attribute_name},
    )
    return dict(results[0])


class TestCreateRecordsItsReservation:
    async def test_a_create_writes_the_value_and_its_record_in_one_step(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """A created object reaches the graph with its number and the record accounting for it at once.

        The record is written by the query that writes the value, so no separate ledger write is
        issued. Were the value to land on its own, the number would read as free and the next object
        would be handed the same one.
        """
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)

        counting_db = CountingInfrahubDatabase.from_db(db=db)
        first = await Node.init(db=counting_db, schema=incident_schema, branch=default_branch.name)
        await first.new(db=counting_db, title="Incident #1")
        await first.save(db=counting_db)

        assert counting_db.count_for(NodeCreateAllQuery.name) == 1
        assert counting_db.count_for(NumberPoolSetReserved.name) == 0, (
            "separate reservation query should not be executed"
        )

        first_number = first.get_attribute(name="number").value
        assert first_number is not None

        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        assert await live_record_count(db=db, node_id=first.get_id(), attribute_name="number") == 1
        reservations = await get_reservations(db=db, pool=incident_pool, branch=default_branch)
        assert reservations == {first.get_id(): first_number}
        assert await get_used_numbers_in_pool(db=db, pool=incident_pool, branch=default_branch) == [first_number]

        edges = await reservation_and_value_edges(db=db, node_id=first.get_id(), attribute_name="number")
        assert edges["pool_id"] == incident_pool.get_id()
        assert edges["record"]["from"] == edges["value_from"], (
            "the record and the value must begin at the same instant, leaving no window between them"
        )
        assert edges["record"] == {
            "branch": GLOBAL_BRANCH_NAME,
            "branch_level": 1,
            "status": "active",
            "from": edges["value_from"],
            "from_user_id": SYSTEM_USER_ID,
            "identifier": first.get_id(),
            "allocated_values": [first_number],
        }

        second = await Node.init(db=db, schema=incident_schema, branch=default_branch.name)
        await second.new(db=db, title="Incident #2")
        await second.save(db=db)
        assert second.get_attribute(name="number").value != first_number, (
            "the number the first object holds must not be handed out again"
        )


class TestNumberPoolGetHeldOutsideRanges:
    async def test_a_branch_keeps_the_value_main_held_when_it_forked(
        self,
        db: InfrahubDatabase,
        register_test_schema: SchemaBranch,
        default_branch: Branch,
        run_number_pool_validation: None,
    ) -> None:
        """Main holds 1 when the branch forks, then moves to 5; the branch, which never writes the number, keeps 1."""
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=default_branch)
        (incident,) = await create_objects(db=db, schema=incident_schema, branch=default_branch.name, start=1, end=1)
        assert incident.get_attribute("number").value == 1
        pools: list[CoreNumberPoolProtocol] = await NodeManager.query(
            db=db, schema=CoreNumberPoolProtocol, branch=default_branch
        )
        incident_pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)
        await create_branch(db=db, branch_name="forked")
        incident_on_main = await NodeManager.get_one(db=db, id=incident.get_id(), branch=default_branch)
        incident_on_main.get_attribute("number").value = 5
        await incident_on_main.save(db=db)

        query = await NumberPoolGetHeldOutsideRanges.init(
            db=db,
            pool_id=incident_pool.get_id(),
            attribute_name="number",
            node_kind=INCIDENT.kind,
            ranges=[[100, 200]],
            listed=20,
        )
        await query.execute(db=db)

        attribute_id = incident.get_attribute("number").id
        assert query.get_data() == (
            2,
            [
                HeldNumber(attribute_id=attribute_id, node_id=incident.get_id(), value=1, branches=("forked",)),
                HeldNumber(
                    attribute_id=attribute_id, node_id=incident.get_id(), value=5, branches=(default_branch.name,)
                ),
            ],
        )


@dataclass
class TwoBranchesDataset:
    """The incident pool, the holding objects by name, and a time before either branch was created."""

    default_branch: Branch
    pool: CoreNumberPoolProtocol
    names_by_id: dict[str, str]
    before_branches: Timestamp


@dataclass(frozen=True)
class TwoBranchesRowsCase:
    name: str
    branch_name: str | None
    before_branches: bool
    expected: list[tuple[int, str, str]]
    include_inherited_branches: bool = True


TWO_BRANCHES_ROWS_CASES = [
    TwoBranchesRowsCase(
        name="every-branch",
        branch_name=None,
        before_branches=False,
        expected=[
            (1, "alpha", "kept"),
            (1, "beta", "kept"),
            (1, "main", "kept"),
            (2, "alpha", "deleted-on-main"),
            (2, "beta", "deleted-on-main"),
            (3, "beta", "created-on-beta"),
            (30, "alpha", "renumbered"),
            (30, "beta", "renumbered"),
            (30, "main", "renumbered"),
        ],
    ),
    TwoBranchesRowsCase(
        name="every-branch-open-main-values-on-main-only",
        branch_name=None,
        before_branches=False,
        include_inherited_branches=False,
        expected=[
            (1, "main", "kept"),
            (2, "alpha", "deleted-on-main"),
            (2, "beta", "deleted-on-main"),
            (3, "beta", "created-on-beta"),
            (30, "main", "renumbered"),
        ],
    ),
    TwoBranchesRowsCase(
        name="main",
        branch_name="main",
        before_branches=False,
        expected=[(1, "main", "kept"), (30, "main", "renumbered")],
    ),
    TwoBranchesRowsCase(
        name="alpha",
        branch_name="alpha",
        before_branches=False,
        expected=[(1, "alpha", "kept"), (2, "alpha", "deleted-on-main"), (30, "alpha", "renumbered")],
    ),
    TwoBranchesRowsCase(
        name="beta",
        branch_name="beta",
        before_branches=False,
        expected=[
            (1, "beta", "kept"),
            (2, "beta", "deleted-on-main"),
            (3, "beta", "created-on-beta"),
            (30, "beta", "renumbered"),
        ],
    ),
    TwoBranchesRowsCase(
        name="before-the-branches",
        branch_name=None,
        before_branches=True,
        expected=[
            (1, "alpha", "kept"),
            (1, "beta", "kept"),
            (1, "main", "kept"),
            (2, "alpha", "deleted-on-main"),
            (2, "beta", "deleted-on-main"),
            (2, "main", "deleted-on-main"),
            (3, "alpha", "renumbered"),
            (3, "beta", "renumbered"),
            (3, "main", "renumbered"),
        ],
    ),
]


@dataclass(frozen=True)
class TwoBranchesFreeValueCase:
    name: str
    before_branches: bool
    min_value: int
    max_value: int
    expected: int | None


TWO_BRANCHES_FREE_VALUE_CASES = [
    TwoBranchesFreeValueCase(name="lowest-free", before_branches=False, min_value=1, max_value=100, expected=4),
    TwoBranchesFreeValueCase(
        name="value-deleted-on-main", before_branches=False, min_value=2, max_value=2, expected=None
    ),
    TwoBranchesFreeValueCase(
        name="lowest-free-before-the-branches", before_branches=True, min_value=1, max_value=100, expected=4
    ),
    TwoBranchesFreeValueCase(
        name="value-renumbered-before-the-branches", before_branches=True, min_value=3, max_value=3, expected=None
    ),
]


class TestNumberPoolReadsWithTwoLiveBranches:
    """Every test reads the one dataset of the class and writes nothing.

    On main, `kept` holds 1, `deleted-on-main` holds 2 and `renumbered` holds 3. After `before_branches`, main
    changes `renumbered` to 30, then `alpha` and `beta` are created. Main then deletes `deleted-on-main`, and
    `created-on-beta` is created on `beta` and takes 3, which no branch holds any more.
    """

    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> TwoBranchesDataset:
        main = default_branch_scope_class
        do_register_test_schema(branch=main)
        await do_run_number_pool_validation(db=db)
        incident_schema = registry.schema.get_node_schema(name=INCIDENT.kind, branch=main)
        pools = await NodeManager.query(db=db, schema=CoreNumberPoolProtocol, branch=main)
        pool = next(pool for pool in pools if pool.get_attribute("node").value == INCIDENT.kind)

        kept, deleted_on_main, renumbered = await create_objects(
            db=db, schema=incident_schema, branch=main.name, start=1, end=3
        )
        before_branches = Timestamp()
        renumbered_on_main = await NodeManager.get_one(db=db, id=renumbered.id, branch=main, raise_on_error=True)
        renumbered_on_main.get_attribute("number").value = 30
        await renumbered_on_main.save(db=db)

        await create_branch(db=db, branch_name="alpha")
        beta = await create_branch(db=db, branch_name="beta")
        await deleted_on_main.delete(db=db)
        (created_on_beta,) = await create_objects(db=db, schema=incident_schema, branch=beta.name, start=4, end=4)

        assert [
            node.get_attribute("number").value for node in (kept, deleted_on_main, renumbered, created_on_beta)
        ] == [1, 2, 3, 3]
        return TwoBranchesDataset(
            default_branch=main,
            pool=pool,
            names_by_id={
                kept.id: "kept",
                deleted_on_main.id: "deleted-on-main",
                renumbered.id: "renumbered",
                created_on_beta.id: "created-on-beta",
            },
            before_branches=before_branches,
        )

    @pytest.mark.parametrize("case", TWO_BRANCHES_ROWS_CASES, ids=[case.name for case in TWO_BRANCHES_ROWS_CASES])
    async def test_allocated_rows(
        self, db: InfrahubDatabase, dataset: TwoBranchesDataset, case: TwoBranchesRowsCase
    ) -> None:
        query = await NumberPoolGetAllocated.init(
            db=db,
            pool=dataset.pool,
            ranges=whole_pool_ranges(dataset.pool),
            branch_name=case.branch_name,
            branch=dataset.default_branch,
            at=dataset.before_branches if case.before_branches else None,
            include_inherited_branches=case.include_inherited_branches,
        )

        await query.execute(db=db)

        assert [(row.value, row.branch, dataset.names_by_id[row.id]) for row in query.get_data()] == case.expected

    @pytest.mark.parametrize("case", TWO_BRANCHES_FREE_VALUE_CASES, ids=lambda case: case.name)
    async def test_free_value(
        self, db: InfrahubDatabase, dataset: TwoBranchesDataset, case: TwoBranchesFreeValueCase
    ) -> None:
        query = await NumberPoolGetFree.init(
            db=db,
            pool=dataset.pool,
            min_value=case.min_value,
            max_value=case.max_value,
            branch=dataset.default_branch,
            at=dataset.before_branches if case.before_branches else None,
        )

        await query.execute(db=db)

        assert query.get_result_value() == case.expected
