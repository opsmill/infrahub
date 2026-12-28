"""The parts of the rollback of a rebase with steps, on the edges of the rebased branch and of the global branch."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import GLOBAL_BRANCH_NAME, InfrahubKind
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.merger.exclusion_plan import OwnerDiffResolution
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.ownership.models import NODE_HOLDER, StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.rebase.branched_from_mover import BranchedFromMover
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import USER_ID, SchemaChangeOfDefaultBranch, run_migrations_of_step
from tests.helpers.branch_edges import StoredEdge, holds_previous_start_time, read_edges
from tests.helpers.ownership import read_owners, set_owners
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
CRATE_KIND = "TestingCrate"
BEACON_KIND = "TestingBeacon"
GROUP_KIND = "TestingGroup"
NAME = {"name": "name", "kind": "Text"}
COLOR = {"name": "color", "kind": "Text", "optional": True}
CODE = {"name": "code", "kind": "Number", "optional": True, "branch": "agnostic"}
NUMBER = {
    "name": "number",
    "kind": "NumberPool",
    "optional": False,
    "read_only": True,
    "parameters": {"start_range": 10, "end_range": 20},
}
SERIAL = {"name": "serial", "kind": "Number", "optional": True, "default_value": 4, "branch": "agnostic"}


@dataclass(frozen=True)
class StoredGraph:
    edges: dict[str, dict[str, StoredEdge]]
    """The edges of the default branch, of the rebased branch and of the global branch, by branch and by ID."""

    nbr_vertices: int

    def with_writes_between(self, *, before: StoredGraph, after: StoredGraph) -> StoredGraph:
        """Return this graph with the edges and the vertices that were added between two other readings."""
        return StoredGraph(
            edges={
                branch_name: edges
                | {
                    edge_id: edge
                    for edge_id, edge in after.edges[branch_name].items()
                    if edge_id not in before.edges[branch_name]
                }
                for branch_name, edges in self.edges.items()
            },
            nbr_vertices=self.nbr_vertices + after.nbr_vertices - before.nbr_vertices,
        )

    def edges_that_start_at(self, *, at: Timestamp, branch_name: str) -> list[StoredEdge]:
        return [edge for edge in self.edges[branch_name].values() if edge.properties["from"] == at.to_string()]

    def edges_that_end_at(self, *, at: Timestamp, branch_name: str) -> list[StoredEdge]:
        return [edge for edge in self.edges[branch_name].values() if edge.properties.get("to") == at.to_string()]


def _types_and_statuses(edges: list[StoredEdge]) -> set[tuple[DatabaseEdgeType, str]]:
    return {(DatabaseEdgeType(edge.edge_type), edge.properties["status"]) for edge in edges}


@dataclass(frozen=True)
class ChangedBranch:
    """A branch and a default branch that both changed after the branch was created."""

    branch: Branch
    schema_changes: list[SchemaChangeOfDefaultBranch]
    owner_lists_of_the_branch: list[OwnerDiffResolution]


@dataclass(frozen=True)
class RebaseWithSteps:
    """A branch that a rebase moved, then migrated in two steps."""

    changed: ChangedBranch
    previous_branched_from: Timestamp
    rebase_at: Timestamp
    step_timestamps: list[Timestamp]
    before_the_move: StoredGraph
    after_the_move: StoredGraph
    """The graph once the branch starts at the rebase time, with the owner lists that the rebase wrote again."""

    after_the_steps: StoredGraph
    before_the_other_write: StoredGraph
    after_the_other_write: StoredGraph
    """The graph once a user of the default branch created a node on the global branch, between the two steps."""

    @property
    def branch(self) -> Branch:
        return self.changed.branch

    def with_the_other_write(self, graph: StoredGraph) -> StoredGraph:
        return graph.with_writes_between(before=self.before_the_other_write, after=self.after_the_other_write)


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node.id


async def _load_on_default_branch(
    db: InfrahubDatabase, default_branch: Branch, kind: dict[str, Any]
) -> SchemaChangeOfDefaultBranch:
    origin_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(kind)))
    candidate_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    validation = origin_schema.validate_update(other=candidate_schema, diff=origin_schema.diff(other=candidate_schema))
    return SchemaChangeOfDefaultBranch(
        origin_schema=origin_schema, candidate_schema=candidate_schema, migrations=validation.migrations
    )


async def _change_both_sides(db: InfrahubDatabase, default_branch: Branch) -> ChangedBranch:
    """Create a branch, change nodes and owner lists on it, then change nodes, owner lists and the schema on the default branch."""
    await load_schema_on_branch(
        db=db,
        branch=default_branch,
        schema=SchemaRoot(
            **schema_file(
                kind_definition("Widget", attributes=[NAME, COLOR, CODE]),
                kind_definition("Crate", attributes=[NAME]),
                kind_definition("Beacon", attributes=[NAME], branch="agnostic"),
                kind_definition("Group", attributes=[NAME]),
            )
        ),
    )
    group_ids = {
        name: await _create(db=db, branch=default_branch, kind=GROUP_KIND, name=name)
        for name in ("first", "of-the-branch", "of-the-default-branch")
    }
    widget_ids = {
        name: await _create(db=db, branch=default_branch, kind=WIDGET_KIND, name=name, color="blue", code=1)
        for name in ("changed", "copied-owners", "deleted")
    }
    template_id = await _create(db=db, branch=default_branch, kind=CRATE_KIND, name="crate")
    await set_owners(db=db, branch=default_branch, node_id=widget_ids["changed"], owner_ids=(group_ids["first"],))

    branch = await create_branch(db=db, branch_name="rebased")
    await _create(db=db, branch=branch, kind=WIDGET_KIND, name="created", color="red", code=2)
    await _create(db=db, branch=branch, kind=CRATE_KIND, name="crate-of-the-branch")
    widget = await NodeManager.get_one(db=db, id=widget_ids["changed"], branch=branch, raise_on_error=True)
    widget.get_attribute(name="color").value = "green"
    await widget.save(db=db)
    owner_ids = tuple(sorted((group_ids["first"], group_ids["of-the-branch"])))
    await set_owners(db=db, branch=branch, node_id=widget_ids["changed"], owner_ids=owner_ids)
    # The rebase closes the mark of a copy from an object template and writes it again, so it ends an edge that it moved.
    await OwnershipRepository(db=db, branch=branch, at=None).write(
        node_id=widget_ids["copied-owners"],
        holder=NODE_HOLDER,
        state=StoredOwnerState(owner_ids=(group_ids["first"],), template_id=template_id),
        write_branch=branch,
        at=Timestamp(),
        user_id=USER_ID,
    )

    await set_owners(
        db=db,
        branch=default_branch,
        node_id=widget_ids["changed"],
        owner_ids=(group_ids["first"], group_ids["of-the-default-branch"]),
    )
    # The rebase ends the global edges of a node that no branch reads once the branch has moved.
    deleted = await NodeManager.get_one(db=db, id=widget_ids["deleted"], branch=default_branch, raise_on_error=True)
    await deleted.delete(db=db)
    crate_schema = registry.schema.get_schema_branch(name=default_branch.name).get(name=CRATE_KIND, duplicate=False)
    return ChangedBranch(
        branch=branch,
        schema_changes=[
            await _load_on_default_branch(db=db, default_branch=default_branch, kind=kind)
            for kind in (
                kind_definition("Widget", attributes=[{**COLOR, "kind": "TextArea"}, NUMBER, SERIAL]),
                {"id": crate_schema.get_id(), "name": "Box", "namespace": "Testing"},
            )
        ],
        owner_lists_of_the_branch=[
            OwnerDiffResolution(node_uuid=widget_ids["changed"], holder=NODE_HOLDER, owner_ids=owner_ids),
            OwnerDiffResolution(
                node_uuid=widget_ids["copied-owners"], holder=NODE_HOLDER, owner_ids=(group_ids["first"],)
            ),
        ],
    )


class FixedOwnerListResolutionReader:
    """Returns the resolutions it was built with for every branch; it reads no diff."""

    def __init__(self, *, resolutions: list[OwnerDiffResolution]) -> None:
        self.resolutions = resolutions

    async def read(self, *, branch: Branch) -> list[OwnerDiffResolution]:
        return self.resolutions


async def _move_branch(
    db: InfrahubDatabase, default_branch: Branch, changed: ChangedBranch, rebase_at: Timestamp
) -> None:
    """Move the edges and the `branched_from` of the branch to the rebase time, with the writes of that transaction."""
    previous_branched_from = Timestamp(changed.branch.get_branched_from())
    mover = BranchedFromMover(
        db=db,
        default_branch=default_branch,
        schema_manager=registry.schema,
        owner_list_resolution_reader=FixedOwnerListResolutionReader(resolutions=changed.owner_lists_of_the_branch),
        log=logging.getLogger(__name__),
    )
    reading = await mover.read_before_move(
        branch=changed.branch,
        previous_branched_from=previous_branched_from,
        rebase_at=rebase_at,
    )
    await BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE).move(branch=changed.branch, at=rebase_at)
    await mover.move(
        branch=changed.branch,
        reading=reading,
        previous_branched_from=previous_branched_from,
        rebase_at=rebase_at,
        user_id=USER_ID,
    )


async def _run_step(
    db: InfrahubDatabase, branch: Branch, schema_change: SchemaChangeOfDefaultBranch, operation_ats: list[Timestamp]
) -> Timestamp:
    """Run the migrations of a schema change of the default branch on the branch, and return their timestamp."""
    at = Timestamp()
    registry.schema.set_schema_branch(
        name=branch.name, schema=schema_change.candidate_schema.duplicate(name=branch.name)
    )
    await run_migrations_of_step(
        db=db,
        branch=branch,
        schema_change=schema_change,
        migrations=schema_change.migrations,
        at=at,
        node_scope=None,
        operation_ats=operation_ats,
    )
    return at


async def _read_graph(db: InfrahubDatabase, default_branch: Branch, branch: Branch) -> StoredGraph:
    results = await db.execute_query(query="MATCH (n) RETURN count(n) AS nbr_vertices", name="test_count_vertices")
    return StoredGraph(
        edges={
            branch_name: await read_edges(db=db, branch_name=branch_name)
            for branch_name in (default_branch.name, branch.name, GLOBAL_BRANCH_NAME)
        },
        nbr_vertices=results[0]["nbr_vertices"],
    )


class TestRollbackOfARebaseWithSteps:
    """The tests run in order on one rebase: each one runs the next part of its rollback."""

    @pytest.fixture(scope="class")
    async def rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RebaseWithSteps:
        """Rebase a branch, and run one step for each of the two schema changes of the default branch.

        The first step changes the kind of an attribute, and adds a `NumberPool` attribute and a branch-agnostic
        attribute. The second step renames a kind.
        """
        main = default_branch_scope_class
        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        changed = await _change_both_sides(db=db, default_branch=main)
        branch = changed.branch
        previous_branched_from = Timestamp(branch.get_branched_from())
        before_the_move = await _read_graph(db=db, default_branch=main, branch=branch)

        rebase_at = Timestamp()
        await _move_branch(db=db, default_branch=main, changed=changed, rebase_at=rebase_at)
        after_the_move = await _read_graph(db=db, default_branch=main, branch=branch)

        first_change, second_change = changed.schema_changes
        first_step_at = await _run_step(db=db, branch=branch, schema_change=first_change, operation_ats=[rebase_at])
        before_the_other_write = await _read_graph(db=db, default_branch=main, branch=branch)
        await _create(db=db, branch=main, kind=BEACON_KIND, name="beacon")
        after_the_other_write = await _read_graph(db=db, default_branch=main, branch=branch)
        second_step_at = await _run_step(
            db=db, branch=branch, schema_change=second_change, operation_ats=[rebase_at, first_step_at]
        )
        return RebaseWithSteps(
            changed=changed,
            previous_branched_from=previous_branched_from,
            rebase_at=rebase_at,
            step_timestamps=[first_step_at, second_step_at],
            before_the_move=before_the_move,
            after_the_move=after_the_move,
            after_the_steps=await _read_graph(db=db, default_branch=main, branch=branch),
            before_the_other_write=before_the_other_write,
            after_the_other_write=after_the_other_write,
        )

    async def test_rollback_at_the_step_timestamps_reverts_the_steps_and_nothing_else(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebase: RebaseWithSteps
    ) -> None:
        first_step_at, second_step_at = rebase.step_timestamps
        graph = rebase.after_the_steps
        written_on_the_branch = graph.edges_that_start_at(at=first_step_at, branch_name=rebase.branch.name)
        # A copy of a moved edge holds the stored start time of that edge.
        assert _types_and_statuses([edge for edge in written_on_the_branch if holds_previous_start_time(edge)]) == {
            (DatabaseEdgeType.HAS_VALUE, "active")
        }
        assert _types_and_statuses(graph.edges_that_start_at(at=first_step_at, branch_name=GLOBAL_BRANCH_NAME)) == {
            (DatabaseEdgeType.IS_RESERVED, "active"),
            (DatabaseEdgeType.HAS_ATTRIBUTE, "active"),
            (DatabaseEdgeType.HAS_VALUE, "active"),
            (DatabaseEdgeType.IS_PROTECTED, "active"),
        }
        assert [
            len(graph.edges_that_end_at(at=step_at, branch_name=rebase.branch.name))
            for step_at in (first_step_at, second_step_at)
        ] == [3, 4]

        await GraphRollbacker(db=db).rollback(
            target_branch=rebase.branch, ats=rebase.step_timestamps, scope=RollbackScope.AT_TIMESTAMP
        )

        assert await _read_graph(
            db=db, default_branch=default_branch_scope_class, branch=rebase.branch
        ) == rebase.with_the_other_write(rebase.after_the_move)

    async def test_only_the_owner_lists_start_at_the_rebase_time_once_the_start_times_are_restored(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebase: RebaseWithSteps
    ) -> None:
        await BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE).restore(branch=rebase.branch)

        graph = await _read_graph(db=db, default_branch=default_branch_scope_class, branch=rebase.branch)
        edges = graph.edges[rebase.branch.name]
        edges_before = rebase.before_the_move.edges[rebase.branch.name]
        written = graph.edges_that_start_at(at=rebase.rebase_at, branch_name=rebase.branch.name)
        assert [edge for edge_id, edge in edges.items() if edge_id not in edges_before] == written
        assert _types_and_statuses(written) == {
            (DatabaseEdgeType.HAS_OWNER, "deleted"),
            (DatabaseEdgeType.HAS_OWNER_SOURCE, "active"),
        }
        ended = graph.edges_that_end_at(at=rebase.rebase_at, branch_name=rebase.branch.name)
        assert [
            edge for edge_id, edge in edges.items() if edge_id in edges_before and edge != edges_before[edge_id]
        ] == (ended)
        assert _types_and_statuses(ended) == {(DatabaseEdgeType.HAS_OWNER_SOURCE, "active")}

    async def test_rollback_on_the_global_branch_alone_leaves_the_rebased_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebase: RebaseWithSteps
    ) -> None:
        before = await _read_graph(db=db, default_branch=default_branch_scope_class, branch=rebase.branch)
        assert _types_and_statuses(before.edges_that_end_at(at=rebase.rebase_at, branch_name=GLOBAL_BRANCH_NAME)) == {
            (DatabaseEdgeType.HAS_ATTRIBUTE, "active"),
            (DatabaseEdgeType.HAS_VALUE, "active"),
            (DatabaseEdgeType.IS_PROTECTED, "active"),
        }

        await GraphRollbacker(db=db).rollback(
            target_branch=registry.get_global_branch(), ats=[rebase.rebase_at], scope=RollbackScope.AT_TIMESTAMP
        )

        after = await _read_graph(db=db, default_branch=default_branch_scope_class, branch=rebase.branch)
        assert after.edges[rebase.branch.name] == before.edges[rebase.branch.name]
        assert (
            after.edges[GLOBAL_BRANCH_NAME]
            == rebase.with_the_other_write(rebase.before_the_move).edges[GLOBAL_BRANCH_NAME]
        )

    async def test_rollback_at_the_rebase_time_after_the_restore_gives_the_graph_from_before_the_move(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, rebase: RebaseWithSteps
    ) -> None:
        await GraphRollbacker(db=db).rollback(
            target_branch=rebase.branch, ats=[rebase.rebase_at], scope=RollbackScope.AT_TIMESTAMP
        )
        rebase.branch.branched_from = rebase.previous_branched_from.to_string()
        await rebase.branch.save(db=db)

        assert await _read_graph(
            db=db, default_branch=default_branch_scope_class, branch=rebase.branch
        ) == rebase.with_the_other_write(rebase.before_the_move)
        for owner_list in rebase.changed.owner_lists_of_the_branch:
            assert await read_owners(db=db, branch=rebase.branch, node_id=owner_list.node_uuid) == owner_list.owner_ids
        await verify_graph(db=db)
