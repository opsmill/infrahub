"""The migrations of a step, on a branch that still holds the edges that it closed before the rebase time."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_scope import BranchDiffNodesScope
from infrahub.core.node import Node
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.constants import StoredSchemaProcessing
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.component.core.rebase.helpers import SchemaChangeOfDefaultBranch, run_migrations_of_step
from tests.helpers.branch_edges import (
    StoredEdge,
    StoredVertex,
    has_end_time,
    holds_previous_start_time,
    read_edges,
)
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, renamed_attribute, schema_file

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

HOLDER_KIND = "TestingHolder"
LABELLED_KIND = "TestingLabelled"
NAME = {"name": "name", "kind": "Text"}
COLOR = {"name": "color", "kind": "Text", "optional": True}
HOLDER = {"name": "holder", "peer": HOLDER_KIND, "cardinality": "one", "optional": True}

DEFAULT_BRANCH_COLOR = "blue"
FIRST_VALUES = {"color": "red", "holder": "holder-2"}
"""The values that the first change of a branch gives a node. The second change closes the edges of these values."""

LAST_VALUES = {"color": "green", "holder": "holder-3"}


@dataclass(frozen=True)
class MigrationCase:
    migration_name: str
    kind_name: str
    """The name of the kind of the case, which no other case changes."""

    change: Callable[[Branch, str], dict[str, Any]]
    """Returns the kind definition that the default branch loads, from the default branch and the kind."""

    kind_after: str | None = None
    """The kind that reads the nodes after the migration, when it is not the kind from before it."""

    values_after: dict[str, Any] | None = field(default_factory=lambda: dict(LAST_VALUES))
    """What a node that the branch changed twice holds after the migration, or None when the node is deleted."""

    changes_of_existing_node: tuple[str, ...] = ("color", "holder")
    """The fields that the branch changes on the node of the default branch.

    It leaves out a change whose edges stay on a vertex that the default branch replaced, because a rebase refuses it.
    """

    values_of_existing_node: dict[str, Any] = field(default_factory=dict)
    """The values of the node of the default branch that are not those of `values_after`."""

    is_on_profiles: bool = False
    """Whether the migration changes the profiles of the kind, and not its nodes. The case then creates profiles."""

    @property
    def kind(self) -> str:
        return f"Testing{self.kind_name}"

    @property
    def node_kind(self) -> str:
        """The kind of the nodes that the migration changes."""
        return f"Profile{self.kind}" if self.is_on_profiles else self.kind


def _kind(name: str, **changes: Any) -> dict[str, Any]:
    return {"name": name, "namespace": "Testing", **changes}


def _schema_id(branch: Branch, kind: str) -> str:
    return registry.schema.get_schema_branch(name=branch.name).get(name=kind, duplicate=False).get_id()


CASES = [
    MigrationCase(
        migration_name="attribute.name.update",
        kind_name="AttributeRenamed",
        change=lambda branch, kind: _kind(
            "AttributeRenamed", attributes=[renamed_attribute(branch, kind, COLOR, "paint")]
        ),
        values_after={"paint": "green", "holder": "holder-3"},
        changes_of_existing_node=("holder",),
        values_of_existing_node={"paint": DEFAULT_BRANCH_COLOR},
    ),
    MigrationCase(
        migration_name="attribute.kind.update",
        kind_name="AttributeKindChanged",
        change=lambda _branch, _kind_name: _kind("AttributeKindChanged", attributes=[{**COLOR, "kind": "TextArea"}]),
    ),
    MigrationCase(
        migration_name="node.attribute.add",
        kind_name="AttributeAdded",
        change=lambda _branch, _kind_name: _kind(
            "AttributeAdded", attributes=[{"name": "size", "kind": "Number", "optional": True, "default_value": 4}]
        ),
        values_after={**LAST_VALUES, "size": 4},
    ),
    MigrationCase(
        migration_name="node.attribute.remove",
        kind_name="AttributeRemoved",
        change=lambda _branch, _kind_name: _kind("AttributeRemoved", attributes=[{**COLOR, "state": "absent"}]),
        values_after={"holder": "holder-3"},
    ),
    MigrationCase(
        migration_name="node.name.update",
        kind_name="Renamed",
        change=lambda branch, kind: {"id": _schema_id(branch, kind), "name": "NewName", "namespace": "Testing"},
        kind_after="TestingNewName",
        changes_of_existing_node=("color",),
        values_of_existing_node={"holder": "holder-1"},
    ),
    MigrationCase(
        migration_name="node.namespace.update",
        kind_name="Moved",
        change=lambda branch, kind: {"id": _schema_id(branch, kind), "name": "Moved", "namespace": "Other"},
        kind_after="OtherMoved",
        changes_of_existing_node=("color",),
        values_of_existing_node={"holder": "holder-1"},
    ),
    MigrationCase(
        migration_name="node.inherit_from.update",
        kind_name="InheritanceChanged",
        change=lambda _branch, _kind_name: _kind("InheritanceChanged", inherit_from=[LABELLED_KIND]),
        kind_after=LABELLED_KIND,
        changes_of_existing_node=("color",),
        values_of_existing_node={"holder": "holder-1"},
    ),
    MigrationCase(
        migration_name="node.relationship.remove",
        kind_name="RelationshipRemoved",
        change=lambda _branch, _kind_name: _kind("RelationshipRemoved", relationships=[{**HOLDER, "state": "absent"}]),
        values_after={"color": "green"},
    ),
    MigrationCase(
        migration_name="node.remove",
        kind_name="Removed",
        change=lambda _branch, _kind_name: _kind("Removed", state="absent"),
        values_after=None,
    ),
    MigrationCase(
        migration_name="attribute.read_only.update",
        kind_name="MadeReadOnly",
        change=lambda _branch, _kind_name: _kind("MadeReadOnly", attributes=[{**COLOR, "read_only": True}]),
        values_after={},
        is_on_profiles=True,
    ),
    MigrationCase(
        migration_name="attribute.unique.update",
        kind_name="MadeUnique",
        change=lambda _branch, _kind_name: _kind("MadeUnique", attributes=[{**COLOR, "unique": True}]),
        values_after={},
        is_on_profiles=True,
    ),
    MigrationCase(
        migration_name="node.uniqueness_constraints.update",
        kind_name="UniqueTogether",
        change=lambda _branch, _kind_name: _kind(
            "UniqueTogether", uniqueness_constraints=[["color__value", "name__value"]]
        ),
        values_after={},
        is_on_profiles=True,
    ),
]


@dataclass(frozen=True)
class RebasedBranch:
    """A branch whose graph is rebased, with two nodes per case that the branch changed twice."""

    branch: Branch
    rebase_at: Timestamp
    created_node_ids: dict[str, str]
    """The node that the branch created for each kind of a case."""

    existing_node_ids: dict[str, str]
    """The node of the default branch that the branch changed for each kind of a case."""


@dataclass(frozen=True)
class Dataset:
    schema_change: SchemaChangeOfDefaultBranch
    with_closed_edges: RebasedBranch
    without_closed_edges: RebasedBranch


def _describe_vertex(vertex: StoredVertex) -> tuple[Any, ...]:
    return (
        tuple(sorted(vertex.labels)),
        *(repr(vertex.properties.get(name)) for name in ("kind", "name", "value", "is_default")),
    )


def _describe_edge(edge: StoredEdge) -> tuple[Any, ...]:
    """Describe an edge with no ID and no time, so that the edges of two branches compare."""
    return (
        edge.edge_type,
        edge.properties["status"],
        has_end_time(edge),
        _describe_vertex(edge.start),
        _describe_vertex(edge.end),
    )


async def _create_node(db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node.id


async def _create_node_of_case(
    db: InfrahubDatabase, branch: Branch, case: MigrationCase, name: str, holder_ids: dict[str, str]
) -> str:
    if case.is_on_profiles:
        return await _create_node(
            db=db, branch=branch, kind=case.node_kind, profile_name=name, color=DEFAULT_BRANCH_COLOR
        )
    return await _create_node(
        db=db,
        branch=branch,
        kind=case.node_kind,
        name=name,
        color=DEFAULT_BRANCH_COLOR,
        holder=holder_ids["holder-1"],
    )


async def _change_node_twice(
    db: InfrahubDatabase,
    branch: Branch,
    case: MigrationCase,
    node_id: str,
    fields: tuple[str, ...],
    holder_ids: dict[str, str],
) -> None:
    for values in (FIRST_VALUES, LAST_VALUES):
        node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
        if "color" in fields:
            node.get_attribute(name="color").value = values["color"]
        if "holder" in fields and not case.is_on_profiles:
            await node.get_relationship(name="holder").update(db=db, data=holder_ids[values["holder"]])
        await node.save(db=db)


async def _create_changed_branch(
    db: InfrahubDatabase, branch_name: str, existing_node_ids: dict[str, str], holder_ids: dict[str, str]
) -> tuple[Branch, dict[str, str]]:
    """Create a branch that changes its schema, and that changes two nodes twice for each case."""
    branch = await create_branch(db=db, branch_name=branch_name)
    await load_schema_on_branch(
        db=db,
        branch=branch,
        schema=SchemaRoot(**schema_file(*(_kind(case.kind_name, label="Label of the branch") for case in CASES))),
    )
    created_node_ids: dict[str, str] = {}
    for case in CASES:
        created_node_ids[case.kind] = await _create_node_of_case(
            db=db, branch=branch, case=case, name="created", holder_ids=holder_ids
        )
        for node_id, fields in (
            (created_node_ids[case.kind], ("color", "holder")),
            (existing_node_ids[case.kind], case.changes_of_existing_node),
        ):
            await _change_node_twice(
                db=db, branch=branch, case=case, node_id=node_id, fields=fields, holder_ids=holder_ids
            )
    return branch, created_node_ids


async def _load_changes_on_default_branch(db: InfrahubDatabase, default_branch: Branch) -> SchemaChangeOfDefaultBranch:
    origin_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    await load_schema_on_branch(
        db=db,
        branch=default_branch,
        schema=SchemaRoot(**schema_file(*(case.change(default_branch, case.kind) for case in CASES))),
    )
    candidate_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    validation = origin_schema.validate_update(other=candidate_schema, diff=origin_schema.diff(other=candidate_schema))
    return SchemaChangeOfDefaultBranch(
        origin_schema=origin_schema, candidate_schema=candidate_schema, migrations=validation.migrations
    )


async def _run_migrations(
    db: InfrahubDatabase, schema_change: SchemaChangeOfDefaultBranch, rebased: RebasedBranch, case: MigrationCase
) -> Counter[tuple[Any, ...]]:
    """Run the migrations of the case as a step after the rebase does, and return the edges that they wrote.

    The edges that the branch had closed before the migrations must stay as they are.
    """
    kinds = {case.kind, case.kind_after}
    migrations = [migration for migration in schema_change.migrations if migration.path.schema_kind in kinds]
    assert case.migration_name in {migration.migration_name for migration in migrations}

    before = await read_edges(db=db, branch_name=rebased.branch.name)
    await run_migrations_of_step(
        db=db,
        branch=rebased.branch,
        schema_change=schema_change,
        migrations=migrations,
        at=Timestamp(),
        node_scope=BranchDiffNodesScope(diff_branch=rebased.branch.name),
        operation_ats=[rebased.rebase_at],
    )

    after = await read_edges(db=db, branch_name=rebased.branch.name)
    assert {edge_id: edge for edge_id, edge in before.items() if has_end_time(edge)}.items() <= after.items()
    new_edges = [edge for edge_id, edge in after.items() if edge_id not in before]
    changed_edges = [edge for edge_id, edge in after.items() if edge_id in before and before[edge_id] != edge]
    return Counter(_describe_edge(edge) for edge in [*new_edges, *changed_edges])


async def _read_values(
    db: InfrahubDatabase, branch: Branch, case: MigrationCase, node_id: str
) -> dict[str, Any] | None:
    """Return the values of the fields of the node that a change of this module names, or None when it is deleted."""
    node = await NodeManager.get_one(db=db, id=node_id, kind=case.kind_after or case.node_kind, branch=branch)
    if node is None:
        return None
    values = {
        name: node.get_attribute(name=name).value
        for name in ("color", "paint", "size")
        if name in node.get_schema().attribute_names
    }
    if not case.is_on_profiles and "holder" in node.get_schema().relationship_names:
        holder = await node.get_relationship(name="holder").get_peer(db=db, raise_on_error=True)
        values["holder"] = holder.get_attribute(name="name").value
    return values


class TestStepsOnABranchThatHoldsClosedEdges:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Dataset:
        """Rebase the graph of two branches with the same changes, after the default branch loaded every change.

        One branch keeps the edges that it closed before the rebase, and these edges of the other one are deleted.
        """
        await load_schema_on_branch(
            db=db,
            branch=default_branch_scope_class,
            schema=SchemaRoot(
                **schema_file(
                    kind_definition("Holder", attributes=[NAME]),
                    *(
                        kind_definition(case.kind_name, attributes=[NAME, COLOR], relationships=[HOLDER])
                        for case in CASES
                    ),
                    generics=[kind_definition("Labelled", attributes=[{**COLOR, "name": "text"}])],
                )
            ),
        )
        holder_ids = {
            name: await _create_node(db=db, branch=default_branch_scope_class, kind=HOLDER_KIND, name=name)
            for name in ("holder-1", "holder-2", "holder-3")
        }
        existing_node_ids = {
            case.kind: await _create_node_of_case(
                db=db, branch=default_branch_scope_class, case=case, name="existing", holder_ids=holder_ids
            )
            for case in CASES
        }
        changed_branches = [
            await _create_changed_branch(
                db=db, branch_name=branch_name, existing_node_ids=existing_node_ids, holder_ids=holder_ids
            )
            for branch_name in ("with-closed-edges", "without-closed-edges")
        ]
        schema_change = await _load_changes_on_default_branch(db=db, default_branch=default_branch_scope_class)

        rebased_branches: list[RebasedBranch] = []
        for branch, created_node_ids in changed_branches:
            coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
            await coordinator.update_branch_diff(base_branch=default_branch_scope_class, diff_branch=branch)
            rebased_branches.append(
                RebasedBranch(
                    branch=branch,
                    rebase_at=Timestamp(),
                    created_node_ids=created_node_ids,
                    existing_node_ids=existing_node_ids,
                )
            )
        with_closed_edges, without_closed_edges = rebased_branches
        await BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE).move(
            branch=with_closed_edges.branch, at=with_closed_edges.rebase_at
        )
        with_closed_edges.branch.branched_from = with_closed_edges.rebase_at.to_string()
        with_closed_edges.branch.status = BranchStatus.OPEN
        await with_closed_edges.branch.save(db=db)
        await rebase_branch_graph(db=db, branch=without_closed_edges.branch, at=without_closed_edges.rebase_at)

        for rebased in rebased_branches:
            registry.schema.set_schema_branch(
                name=rebased.branch.name,
                schema=await registry.schema.load_schema_from_db(db=db, branch=rebased.branch),
            )
        return Dataset(
            schema_change=schema_change,
            with_closed_edges=with_closed_edges,
            without_closed_edges=without_closed_edges,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.migration_name) for case in CASES])
    async def test_migration_writes_what_it_writes_without_the_closed_edges(
        self, db: InfrahubDatabase, dataset: Dataset, case: MigrationCase
    ) -> None:
        stored_schema_hash = await self._read_hash_of_stored_schema(db=db, branch=dataset.with_closed_edges.branch)

        written = await _run_migrations(
            db=db, schema_change=dataset.schema_change, rebased=dataset.with_closed_edges, case=case
        )

        assert written.total() > 0
        assert written == await _run_migrations(
            db=db, schema_change=dataset.schema_change, rebased=dataset.without_closed_edges, case=case
        )
        await self._assert_values(db=db, rebased=dataset.with_closed_edges, case=case)
        assert (
            await self._read_hash_of_stored_schema(db=db, branch=dataset.with_closed_edges.branch) == stored_schema_hash
        )

    async def test_graph_is_valid_after_the_closed_edges_are_deleted(
        self, db: InfrahubDatabase, dataset: Dataset
    ) -> None:
        rebased = dataset.with_closed_edges
        graph_rebaser = BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE)
        edges_before = await read_edges(db=db, branch_name=rebased.branch.name)
        nbr_edges_ended_before_the_rebase = len(
            [
                edge
                for edge in edges_before.values()
                if has_end_time(edge) and edge.properties["to"] < rebased.rebase_at.to_string()
            ]
        )

        nbr_deleted = await graph_rebaser.delete_closed_edges(branch=rebased.branch, at=rebased.rebase_at)

        assert nbr_deleted == nbr_edges_ended_before_the_rebase > 0
        await graph_rebaser.remove_start_times(branch=rebased.branch)

        edges = await read_edges(db=db, branch_name=rebased.branch.name)
        assert [edge for edge in edges.values() if holds_previous_start_time(edge)] == []
        for case in CASES:
            await self._assert_values(db=db, rebased=rebased, case=case)
        await verify_graph(db=db)

    async def _read_hash_of_stored_schema(self, db: InfrahubDatabase, branch: Branch) -> str:
        schema = await registry.schema.load_schema_from_db(db=db, branch=branch, processing=StoredSchemaProcessing.NONE)
        return schema.get_hash()

    async def _assert_values(self, db: InfrahubDatabase, rebased: RebasedBranch, case: MigrationCase) -> None:
        created = await _read_values(
            db=db, branch=rebased.branch, case=case, node_id=rebased.created_node_ids[case.kind]
        )
        existing = await _read_values(
            db=db, branch=rebased.branch, case=case, node_id=rebased.existing_node_ids[case.kind]
        )
        assert created == case.values_after
        assert existing == (
            None if case.values_after is None else {**case.values_after, **case.values_of_existing_node}
        )
