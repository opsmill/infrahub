"""A graph merge that is given the schema kinds to leave out merges the data of a branch and no schema vertex."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import DiffAction
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.model.path import BranchTrackingId, ConflictSelection
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.helpers.schema import CAR_SCHEMA, save_schema

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_KIND = "TestingCar"
PERSON_KIND = "TestingPerson"
TAG_KIND = "TestingTag"
MANUFACTURER_KIND = "TestingManufacturer"
MAKER_KIND = "TestingMaker"
SCHEMA_USER_ID = "schema-user"

ADD_NBR_DOORS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=CAR_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="nbr_doors",
    value={"name": "nbr_doors", "kind": "Number", "optional": True},
)
RENAME_HEIGHT = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=PERSON_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="height",
    property_name="name",
    value="height_cm",
)
REMOVE_TAG = SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=TAG_KIND)
RENAME_MANUFACTURER = [
    SchemaOperation(
        operation_type=SchemaOperationType.NODE_RENAME,
        kind=MANUFACTURER_KIND,
        value={"name": "Maker", "namespace": "Testing"},
    ),
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=CAR_KIND,
        section=SchemaOperationSection.RELATIONSHIPS,
        element_name="manufacturer",
        property_name="peer",
        value=MAKER_KIND,
    ),
]


def _relabel(color_label: str, person_label: str) -> list[SchemaOperation]:
    return [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=CAR_KIND,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
            property_name="label",
            value=color_label,
        ),
        SchemaOperation(
            operation_type=SchemaOperationType.NODE_PROPERTY,
            kind=PERSON_KIND,
            property_name="label",
            value=person_label,
        ),
    ]


async def _load_operations(db: InfrahubDatabase, branch: Branch, operations: Sequence[SchemaOperation]) -> None:
    """Apply the operations to the schema of the branch, save it and run its migrations on the branch."""
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=branch_schema,
        operations=operations,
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
        user_id=SCHEMA_USER_ID,
        step_id=None,
    )


async def _kinds_with_an_edge_written_at(
    db: InfrahubDatabase, branch: Branch, at: Timestamp, kinds: Sequence[str]
) -> set[str]:
    """Return the kinds of `kinds` with an edge of the branch that starts or ends at `at`.

    An edge counts when it touches a vertex of the kind, or an attribute or relationship vertex of it.
    """
    query = """
    MATCH (n:Node)
    WHERE n.kind IN $kinds
    AND (
        EXISTS {
            MATCH (n)-[e]-()
            WHERE e.branch = $branch AND (e.from = $at OR e.to = $at)
        }
        OR EXISTS {
            MATCH (n)-[:HAS_ATTRIBUTE|IS_RELATED]-(:Attribute|Relationship)-[e]-()
            WHERE e.branch = $branch AND (e.from = $at OR e.to = $at)
        }
    )
    RETURN DISTINCT n.kind AS kind
    """
    records = await db.execute_query(
        query=query, params={"kinds": list(kinds), "branch": branch.name, "at": at.to_string()}
    )
    return {str(record["kind"]) for record in records}


async def _vertices_stamped_at(db: InfrahubDatabase, at: Timestamp, kinds: Sequence[str]) -> set[str]:
    """Return the kinds of `kinds` with a vertex, or an attribute or relationship vertex, whose `updated_at` is `at`."""
    query = """
    MATCH (n:Node)
    WHERE n.kind IN $kinds
    CALL (n) {
        RETURN n AS vertex
        UNION
        MATCH (n)-[:HAS_ATTRIBUTE|IS_RELATED]-(vertex:Attribute|Relationship)
        RETURN vertex
    }
    WITH n, vertex
    WHERE vertex.updated_at = $at
    RETURN DISTINCT n.kind AS kind
    """
    records = await db.execute_query(query=query, params={"kinds": list(kinds), "at": at.to_string()})
    return {str(record["kind"]) for record in records}


async def _name_on(db: InfrahubDatabase, branch: Branch, node_id: str) -> str | None:
    node = await NodeManager.get_one(db=db, branch=branch, id=node_id)
    return None if node is None else node.name.value


@dataclass(frozen=True)
class MergedBranch:
    branch: Branch
    merge_at: Timestamp
    core_schema: SchemaBranch
    person_id: str
    car_id: str
    tag_id: str
    manufacturer_id: str
    added_car_id: str
    nbr_doors_attribute_id: str
    color_attribute_id: str
    person_schema_id: str
    names_on_default_branch_before_merge: dict[str, str | None]
    conflicts: dict[str, ConflictSelection | None]


class TestMergeWithoutSchemaVertices:
    @pytest.fixture(autouse=True)
    def _setup_core_schema(self) -> None:
        """Replace the fixture of this name that empties the database for each test, because the tests share one merge."""

    @pytest.fixture(scope="class")
    async def merged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> MergedBranch:
        default_branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await save_schema(db=db, schema=CAR_SCHEMA)
        default_schema = registry.schema.get_schema_branch(name=default_branch.name)
        color_attribute_id = default_schema.get(name=CAR_KIND, duplicate=False).get_attribute(name="color").get_id()
        person_schema_id = default_schema.get(name=PERSON_KIND, duplicate=False).get_id()

        person = await Node.init(db=db, schema=PERSON_KIND, branch=default_branch)
        await person.new(db=db, name="John", height=180)
        await person.save(db=db)
        manufacturer = await Node.init(db=db, schema=MANUFACTURER_KIND, branch=default_branch)
        await manufacturer.new(db=db, name="Acme")
        await manufacturer.save(db=db)
        car = await Node.init(db=db, schema=CAR_KIND, branch=default_branch)
        await car.new(db=db, name="accord", color="blue", owner=person.id, manufacturer=manufacturer.id)
        await car.save(db=db)
        tag = await Node.init(db=db, schema=TAG_KIND, branch=default_branch)
        await tag.new(db=db, name="fast")
        await tag.save(db=db)

        branch = await create_branch(db=db, branch_name="schema-and-data")
        await _load_operations(db=db, branch=branch, operations=[ADD_NBR_DOORS])
        branch_schema = registry.schema.get_schema_branch(name=branch.name)
        nbr_doors_attribute_id = (
            branch_schema.get(name=CAR_KIND, duplicate=False).get_attribute(name="nbr_doors").get_id()
        )
        await _load_operations(db=db, branch=branch, operations=[RENAME_HEIGHT])
        await _load_operations(db=db, branch=branch, operations=[REMOVE_TAG])
        await _load_operations(db=db, branch=branch, operations=RENAME_MANUFACTURER)
        await _load_operations(
            db=db, branch=branch, operations=_relabel(color_label="Paint", person_label="Individual")
        )
        await _load_operations(
            db=db, branch=default_branch, operations=_relabel(color_label="Colour", person_label="Human")
        )

        person_on_branch = await NodeManager.get_one(db=db, branch=branch, id=person.id, raise_on_error=True)
        person_on_branch.name.value = "Johnny"
        await person_on_branch.save(db=db)
        added_car = await Node.init(db=db, schema=CAR_KIND, branch=branch)
        await added_car.new(
            db=db, name="civic", color="red", nbr_doors=2, owner=person.id, manufacturer=manufacturer.id
        )
        await added_car.save(db=db)

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=default_branch)
        tracking_id = BranchTrackingId(name=branch.name)
        selections = {
            f"data/{color_attribute_id}/label/value": ConflictSelection.DIFF_BRANCH,
            f"data/{person_schema_id}/label/value": ConflictSelection.BASE_BRANCH,
        }
        async for conflict_path, conflict in diff_repository.get_all_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=tracking_id
        ):
            await diff_repository.update_conflict_by_id(conflict_id=conflict.uuid, selection=selections[conflict_path])
        conflicts = {
            conflict_path: conflict.selected_branch
            async for conflict_path, conflict in diff_repository.get_all_conflicts_for_diff(
                diff_branch_name=branch.name, tracking_id=tracking_id
            )
        }

        names_before_merge = {
            node_id: await _name_on(db=db, branch=default_branch, node_id=node_id)
            for node_id in (person.id, added_car.id, tag.id)
        }

        merge_at = Timestamp()
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch)
        await diff_merger.merge_graph(at=merge_at, excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS)

        return MergedBranch(
            branch=branch,
            merge_at=merge_at,
            core_schema=core_schema,
            person_id=person.id,
            car_id=car.id,
            tag_id=tag.id,
            manufacturer_id=manufacturer.id,
            added_car_id=added_car.id,
            nbr_doors_attribute_id=nbr_doors_attribute_id,
            color_attribute_id=color_attribute_id,
            person_schema_id=person_schema_id,
            names_on_default_branch_before_merge=names_before_merge,
            conflicts=conflicts,
        )

    @pytest.fixture(scope="class")
    async def diff_repository(self, db: InfrahubDatabase, default_branch_scope_class: Branch) -> DiffRepository:
        return await get_component_registry().get_component(DiffRepository, db=db, branch=default_branch_scope_class)

    async def test_the_created_nodes_are_the_car_and_the_schema_attribute_that_the_branch_added(
        self, diff_repository: DiffRepository, merged: MergedBranch
    ) -> None:
        uuids = await diff_repository.get_created_node_uuids(
            diff_branch_name=merged.branch.name, tracking_id=BranchTrackingId(name=merged.branch.name)
        )

        assert uuids == sorted([merged.added_car_id, merged.nbr_doors_attribute_id])

    async def test_a_node_whose_kind_a_migration_changed_is_added_and_removed_in_the_diff_and_is_not_a_created_node(
        self, diff_repository: DiffRepository, merged: MergedBranch
    ) -> None:
        tracking_id = BranchTrackingId(name=merged.branch.name)
        added_uuids = await diff_repository.get_affected_node_uuids(
            diff_branch_name=merged.branch.name, tracking_id=tracking_id, include_actions=[DiffAction.ADDED]
        )
        removed_uuids = await diff_repository.get_affected_node_uuids(
            diff_branch_name=merged.branch.name, tracking_id=tracking_id, include_actions=[DiffAction.REMOVED]
        )

        created_uuids = await diff_repository.get_created_node_uuids(
            diff_branch_name=merged.branch.name, tracking_id=tracking_id
        )

        assert merged.manufacturer_id in added_uuids
        assert merged.manufacturer_id in removed_uuids
        assert merged.manufacturer_id not in created_uuids

    async def test_the_merge_writes_no_edge_on_a_schema_vertex(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedBranch
    ) -> None:
        data_kinds = [CAR_KIND, PERSON_KIND, TAG_KIND, MANUFACTURER_KIND, MAKER_KIND]

        assert (
            await _kinds_with_an_edge_written_at(
                db=db, branch=default_branch_scope_class, at=merged.merge_at, kinds=INTERNAL_SCHEMA_NODE_KINDS
            )
            == set()
        )
        assert await _kinds_with_an_edge_written_at(
            db=db, branch=default_branch_scope_class, at=merged.merge_at, kinds=data_kinds
        ) == set(data_kinds)

    async def test_the_merge_stamps_no_schema_vertex(self, db: InfrahubDatabase, merged: MergedBranch) -> None:
        assert await _vertices_stamped_at(db=db, at=merged.merge_at, kinds=INTERNAL_SCHEMA_NODE_KINDS) == set()
        assert await _vertices_stamped_at(db=db, at=merged.merge_at, kinds=[CAR_KIND, PERSON_KIND]) == {
            CAR_KIND,
            PERSON_KIND,
        }

    async def test_the_default_branch_keeps_its_stored_schema(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedBranch
    ) -> None:
        stored = await registry.schema.load_schema_from_db(
            db=db, branch=default_branch_scope_class, schema=merged.core_schema.duplicate()
        )
        car = stored.get(name=CAR_KIND, duplicate=False)
        person = stored.get(name=PERSON_KIND, duplicate=False)

        assert sorted(car.attribute_names) == ["color", "description", "name"]
        assert sorted(person.attribute_names) == ["age", "description", "height", "name"]
        assert car.get_relationship(name="manufacturer").peer == MANUFACTURER_KIND
        assert (stored.has(name=TAG_KIND), stored.has(name=MANUFACTURER_KIND), stored.has(name=MAKER_KIND)) == (
            True,
            True,
            False,
        )

    async def test_a_schema_vertex_with_a_resolved_conflict_keeps_the_value_of_the_default_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedBranch
    ) -> None:
        stored = await registry.schema.load_schema_from_db(
            db=db, branch=default_branch_scope_class, schema=merged.core_schema.duplicate()
        )

        assert merged.conflicts == {
            f"data/{merged.color_attribute_id}/label/value": ConflictSelection.DIFF_BRANCH,
            f"data/{merged.person_schema_id}/label/value": ConflictSelection.BASE_BRANCH,
        }
        assert stored.get(name=CAR_KIND, duplicate=False).get_attribute(name="color").label == "Colour"
        assert stored.get(name=PERSON_KIND, duplicate=False).label == "Human"

    async def test_the_data_nodes_of_the_branch_are_merged(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedBranch
    ) -> None:
        names_after_merge = {
            node_id: await _name_on(db=db, branch=default_branch_scope_class, node_id=node_id)
            for node_id in (merged.person_id, merged.added_car_id, merged.tag_id)
        }

        assert merged.names_on_default_branch_before_merge == {
            merged.person_id: "John",
            merged.added_car_id: None,
            merged.tag_id: "fast",
        }
        assert names_after_merge == {merged.person_id: "Johnny", merged.added_car_id: "civic", merged.tag_id: None}

    async def test_the_graph_is_valid_after_the_merge(self, db: InfrahubDatabase, merged: MergedBranch) -> None:
        await verify_graph(db=db)


def _relabel_color(label: str) -> list[SchemaOperation]:
    return [
        SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind=CAR_KIND,
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
            property_name="label",
            value=label,
        )
    ]


@dataclass(frozen=True)
class MergedUndoneChange:
    merge_at: Timestamp
    core_schema: SchemaBranch
    original_label: str
    schema_vertices_in_the_diff: list[str]
    """The UUID of each diff node of a schema kind, read before the merge."""


class TestMergeOfASchemaChangeThatTheBranchUndid:
    """The branch changes the label of an attribute and sets it back, so its diff holds no schema vertex."""

    @pytest.fixture(autouse=True)
    def _setup_core_schema(self) -> None:
        """Replace the fixture of this name that empties the database for each test, because the tests share one merge."""

    @pytest.fixture(scope="class")
    async def merged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> MergedUndoneChange:
        default_branch = default_branch_scope_class
        core_schema = register_core_models_schema_scope_class.duplicate()
        await save_schema(db=db, schema=CAR_SCHEMA)
        color = registry.schema.get_schema_branch(name=default_branch.name).get(name=CAR_KIND).get_attribute("color")
        original_label = str(color.label)

        branch = await create_branch(db=db, branch_name="undone-change")
        await _load_operations(db=db, branch=branch, operations=_relabel_color(label="Paint"))
        await _load_operations(db=db, branch=branch, operations=_relabel_color(label=original_label))
        await _load_operations(db=db, branch=default_branch, operations=_relabel_color(label="Colour"))

        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
        await diff_coordinator.update_branch_diff(base_branch=default_branch, diff_branch=branch)
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=default_branch)
        tracking_id = BranchTrackingId(name=branch.name)
        every_uuid = await diff_repository.get_affected_node_uuids(
            diff_branch_name=branch.name, tracking_id=tracking_id, exclude_actions=()
        )
        data_uuids = await diff_repository.get_affected_node_uuids(
            diff_branch_name=branch.name,
            tracking_id=tracking_id,
            exclude_actions=(),
            exclude_kinds=INTERNAL_SCHEMA_NODE_KINDS,
        )

        merge_at = Timestamp()
        diff_merger = await component_registry.get_component(DiffMerger, db=db, branch=branch)
        await diff_merger.merge_graph(at=merge_at, excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS)

        return MergedUndoneChange(
            merge_at=merge_at,
            core_schema=core_schema,
            original_label=original_label,
            schema_vertices_in_the_diff=sorted(set(every_uuid) - set(data_uuids)),
        )

    async def test_the_merge_writes_no_edge_on_a_schema_vertex(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedUndoneChange
    ) -> None:
        assert merged.schema_vertices_in_the_diff == []

        written_kinds = await _kinds_with_an_edge_written_at(
            db=db, branch=default_branch_scope_class, at=merged.merge_at, kinds=INTERNAL_SCHEMA_NODE_KINDS
        )

        assert written_kinds == set()

    async def test_the_default_branch_keeps_its_label(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, merged: MergedUndoneChange
    ) -> None:
        stored = await registry.schema.load_schema_from_db(
            db=db, branch=default_branch_scope_class, schema=merged.core_schema.duplicate()
        )

        assert (merged.original_label, stored.get(name=CAR_KIND).get_attribute("color").label) == (
            "Color",
            "Colour",
        )
