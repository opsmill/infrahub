"""A node scope resolves to the nodes created in a window on given branches, or to the changed nodes of a branch's diff."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.diff.parent_node_adder import DiffParentNodeAdder
from infrahub.core.diff.repository.deserializer import EnrichedDiffDeserializer
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_scope import (
    BranchDiffNodesScope,
    CreatedNodesScope,
    CreatedNodeUuidsQuery,
    MigrationNodeScopeResolver,
)
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.migrations.schema.selection_dataset import (
    BEACON_KIND,
    GADGET_KIND,
    WIDGET_KIND,
    build_node_kind_update_migration,
    load_selection_schema,
    population,
)
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema import CAR_SCHEMA, save_schema

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

RENAMED_WIDGET_KIND = "SelxWidget"
WHOLE_GRAPH_SCANS = ("AllNodesScan", "AllRelationshipsScan", "RelationshipTypeScan", "RelationshipIndexScan")

CAR_KIND = "TestingCar"
PERSON_KIND = "TestingPerson"
MANUFACTURER_KIND = "TestingManufacturer"
ADD_NBR_DOORS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=CAR_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="nbr_doors",
    value={"name": "nbr_doors", "kind": "Number", "optional": True},
)


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, **values: object) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node.get_id()


def _resolver(db: InfrahubDatabase) -> MigrationNodeScopeResolver:
    return MigrationNodeScopeResolver(db=db, diff_repository=_diff_repository(db=db))


def _diff_repository(db: InfrahubDatabase) -> DiffRepository:
    return DiffRepository(db=db, deserializer=EnrichedDiffDeserializer(parent_adder=DiffParentNodeAdder()))


@dataclass(frozen=True)
class WindowData:
    branch: Branch
    window_start: Timestamp
    window_end: Timestamp
    node_ids: dict[str, str]


class TestNodesCreatedInAWindow:
    @pytest.fixture(scope="class")
    async def window_data(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_group_schema_scope_class: None
    ) -> WindowData:
        """Widgets and branch-agnostic beacons created before, inside and after a window that starts with a branch."""
        main = default_branch_scope_class
        load_selection_schema(default_branch=main)
        node_ids: dict[str, str] = {}
        node_ids["widget_before"] = await _create(db, main, WIDGET_KIND, name="widget-before")
        node_ids["beacon_before"] = await _create(db, main, BEACON_KIND, name="beacon-before")

        branch = await create_branch(db=db, branch_name="window-branch")
        window_start = Timestamp(branch.get_branched_from()).add(microseconds=1)

        node_ids["widget_inside"] = await _create(db, main, WIDGET_KIND, name="widget-inside")
        node_ids["beacon_inside"] = await _create(db, main, BEACON_KIND, name="beacon-inside")
        node_ids["widget_deleted_inside"] = await _create(db, main, WIDGET_KIND, name="widget-deleted-inside")
        deleted = await NodeManager.get_one(
            db=db, id=node_ids["widget_deleted_inside"], branch=main, raise_on_error=True
        )
        await deleted.delete(db=db)
        node_ids["widget_on_branch"] = await _create(db, branch, WIDGET_KIND, name="widget-on-branch")

        # The kind migration replaces the vertex of each active widget of the default branch and keeps its UUID
        kind_migration = build_node_kind_update_migration(main, WIDGET_KIND, namespace="Selx")
        result = await kind_migration.execute(migration_input=MigrationInput(db=db, at=Timestamp()), branch=main)
        assert result.errors == []
        assert result.nbr_migrations_executed == 2

        window_end = Timestamp()
        node_ids["gadget_after"] = await _create(db, main, GADGET_KIND, name="gadget-after")
        await verify_graph(db=db, kinds=[*population(WIDGET_KIND), *population(RENAMED_WIDGET_KIND), BEACON_KIND])
        return WindowData(branch=branch, window_start=window_start, window_end=window_end, node_ids=node_ids)

    async def test_window_on_the_default_branch_returns_the_nodes_created_inside_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, window_data: WindowData
    ) -> None:
        scope = CreatedNodesScope(
            branches=[default_branch_scope_class.name],
            created_from=window_data.window_start,
            created_to=window_data.window_end,
        )

        node_ids = await _resolver(db=db).resolve(scope=scope)

        assert node_ids == sorted(
            [window_data.node_ids["widget_inside"], window_data.node_ids["widget_deleted_inside"]]
        )

    async def test_window_on_the_default_and_global_branches_adds_the_nodes_of_a_branch_agnostic_kind(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, window_data: WindowData
    ) -> None:
        scope = CreatedNodesScope(
            branches=[default_branch_scope_class.name, GLOBAL_BRANCH_NAME],
            created_from=window_data.window_start,
            created_to=window_data.window_end,
        )

        node_ids = await _resolver(db=db).resolve(scope=scope)

        assert node_ids == sorted(
            [
                window_data.node_ids["widget_inside"],
                window_data.node_ids["widget_deleted_inside"],
                window_data.node_ids["beacon_inside"],
            ]
        )

    async def test_window_on_another_branch_returns_only_the_nodes_created_on_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, window_data: WindowData
    ) -> None:
        scope = CreatedNodesScope(
            branches=[window_data.branch.name],
            created_from=window_data.window_start,
            created_to=window_data.window_end,
        )

        node_ids = await _resolver(db=db).resolve(scope=scope)

        assert node_ids == [window_data.node_ids["widget_on_branch"]]

    async def test_window_that_ends_where_it_starts_returns_no_node(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, window_data: WindowData
    ) -> None:
        scope = CreatedNodesScope(
            branches=[default_branch_scope_class.name, GLOBAL_BRANCH_NAME],
            created_from=window_data.window_start,
            created_to=window_data.window_start,
        )

        assert await _resolver(db=db).resolve(scope=scope) == []

    async def test_window_read_seeks_the_index_on_the_start_of_the_edges(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, window_data: WindowData
    ) -> None:
        await refresh_planner_statistics(db=db)
        query = CreatedNodeUuidsQuery(
            branches=[default_branch_scope_class.name, GLOBAL_BRANCH_NAME],
            created_from=window_data.window_start,
            created_to=window_data.window_end,
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        window_seeks = [
            operator
            for operator in plan_operators
            if "RelationshipIndexSeek" in operator and "IS_PART_OF(from)" in operator
        ]
        assert len(window_seeks) == 1, plan_operators
        scans = [
            operator
            for operator in plan_operators
            if any(scan in operator.partition(": ")[0] for scan in WHOLE_GRAPH_SCANS)
        ]
        assert scans == []


async def _load_operation(db: InfrahubDatabase, branch: Branch, operation: SchemaOperation) -> None:
    """Apply the operation to the schema of the branch, save it and run its migrations on the branch."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=branch_schema,
        operations=[operation],
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
    )
    assert candidate.validation.errors == []
    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.DIRECT),
    )
    await coordinator.execute(
        branch=branch,
        origin_schema=branch_schema,
        rollback_schema=branch_schema,
        candidate_schema=candidate.schema,
        at=Timestamp(),
        diff=candidate.validation.diff,
        migrations=candidate.validation.migrations,
        user_id="schema-user",
        step_id=None,
    )


async def _kinds_of(db: InfrahubDatabase, node_ids: set[str]) -> set[str]:
    records = await db.execute_query(
        query="MATCH (n:Node) WHERE n.uuid IN $node_ids RETURN DISTINCT n.kind AS kind",
        params={"node_ids": sorted(node_ids)},
    )
    return {record["kind"] for record in records}


@dataclass(frozen=True)
class DiffData:
    branch: Branch
    node_ids: dict[str, str]


class TestNodesOfABranchDiff:
    @pytest.fixture(scope="class")
    async def diff_data(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> DiffData:
        """A branch that added an attribute to the car kind, changed a person and created a car, with its diff."""
        main = default_branch_scope_class
        await save_schema(db=db, schema=CAR_SCHEMA)
        node_ids: dict[str, str] = {}
        node_ids["owner"] = await _create(db, main, PERSON_KIND, name="John", height=180)
        node_ids["bystander"] = await _create(db, main, PERSON_KIND, name="Jane", height=170)
        node_ids["manufacturer"] = await _create(db, main, MANUFACTURER_KIND, name="Acme")
        node_ids["car"] = await _create(
            db,
            main,
            CAR_KIND,
            name="accord",
            color="blue",
            owner=node_ids["owner"],
            manufacturer=node_ids["manufacturer"],
        )

        branch = await create_branch(db=db, branch_name="diff-branch")
        await _load_operation(db=db, branch=branch, operation=ADD_NBR_DOORS)
        bystander = await NodeManager.get_one(db=db, branch=branch, id=node_ids["bystander"], raise_on_error=True)
        bystander.height.value = 171
        await bystander.save(db=db)
        node_ids["car_on_branch"] = await _create(
            db,
            branch,
            CAR_KIND,
            name="civic",
            color="red",
            nbr_doors=2,
            owner=node_ids["owner"],
            manufacturer=node_ids["manufacturer"],
        )
        node_ids["person_on_default_branch"] = await _create(db, main, PERSON_KIND, name="Jim", height=160)

        diff_coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=main, diff_branch=branch)
        return DiffData(branch=branch, node_ids=node_ids)

    async def test_diff_scope_returns_the_created_and_changed_nodes_and_no_schema_node(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, diff_data: DiffData
    ) -> None:
        scope = BranchDiffNodesScope(diff_branch=diff_data.branch.name)

        node_ids = await _resolver(db=db).resolve(scope=scope)

        assert node_ids == sorted(
            diff_data.node_ids[name] for name in ("bystander", "car_on_branch", "owner", "manufacturer", "car")
        )

    async def test_diff_scope_leaves_out_the_schema_nodes_that_the_diff_lists(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, diff_data: DiffData
    ) -> None:
        diff_repository = _diff_repository(db=db)
        scope = BranchDiffNodesScope(diff_branch=diff_data.branch.name)

        node_ids = await MigrationNodeScopeResolver(db=db, diff_repository=diff_repository).resolve(scope=scope)

        diff_node_ids = await diff_repository.get_affected_node_uuids(
            diff_branch_name=diff_data.branch.name, tracking_id=BranchTrackingId(name=diff_data.branch.name)
        )
        left_out = set(diff_node_ids) - set(node_ids)
        assert await _kinds_of(db=db, node_ids=left_out) == {"SchemaAttribute", "SchemaNode"}
        assert await _kinds_of(db=db, node_ids=set(node_ids)) == {CAR_KIND, PERSON_KIND, MANUFACTURER_KIND}
