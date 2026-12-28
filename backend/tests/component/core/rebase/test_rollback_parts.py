"""The revert of a rebase, on the edges of the rebased branch and of the global branch."""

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
from infrahub.core.rebase.branched_from_mover import BranchedFromMover
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.rollback_parts import RebaseGraphReverter
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import USER_ID, SchemaChangeOfDefaultBranch, run_migrations_of_step
from tests.helpers.branch_edges import StoredEdge, holds_previous_start_time, read_edges
from tests.helpers.db_query_failer import InjectedQueryError, StoppingQueryInfrahubDatabase
from tests.helpers.ownership import read_owners, set_owners
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file
from tests.helpers.stopped_rebase_move import NBR_EDGES_OF_THE_FIRST_BATCH, stop_restore_after_its_first_batch

if TYPE_CHECKING:
    from collections.abc import Sequence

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
    """The edges of the default branch, the rebased branch, the other branch and the global branch, by branch and by ID."""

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
    other_branch: Branch
    """A branch that no test rebases."""

    schema_of_the_branch: SchemaBranch
    schema_changes: list[SchemaChangeOfDefaultBranch]
    owner_lists_of_the_branch: list[OwnerDiffResolution]


@dataclass(frozen=True)
class MovedBranch:
    """A branch that a rebase moved, then migrated in steps, while other users created nodes."""

    changed: ChangedBranch
    default_branch: Branch
    previous_branched_from: Timestamp
    rebase_at: Timestamp
    step_timestamps: list[Timestamp]
    before_the_move: StoredGraph
    after_the_move: StoredGraph
    """The graph once the branch starts at the rebase time, with the owner lists that the rebase wrote again."""

    before_the_other_writes: StoredGraph
    after_the_other_writes: StoredGraph
    """The graph once other users created a node on the global branch, and one at the rebase time on two other branches."""

    @property
    def branch(self) -> Branch:
        return self.changed.branch

    def with_writes_of_other_users(self, graph: StoredGraph) -> StoredGraph:
        return graph.with_writes_between(before=self.before_the_other_writes, after=self.after_the_other_writes)

    async def read_graph(self, db: InfrahubDatabase) -> StoredGraph:
        return await _read_graph(db=db, default_branch=self.default_branch, changed=self.changed)


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, at: Timestamp | None = None, **values: Any) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch, at=at)
    await node.new(db=db, **values)
    await node.save(db=db, at=at)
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
    schema_changes = [
        await _load_on_default_branch(db=db, default_branch=default_branch, kind=kind)
        for kind in (
            kind_definition("Widget", attributes=[{**COLOR, "kind": "TextArea"}, NUMBER, SERIAL]),
            {"id": crate_schema.get_id(), "name": "Box", "namespace": "Testing"},
        )
    ]
    return ChangedBranch(
        branch=branch,
        # The branch is created last, because the rebase ends no global edge of a node that another branch reads.
        other_branch=await create_branch(db=db, branch_name="other"),
        schema_of_the_branch=registry.schema.get_schema_branch(name=branch.name).duplicate(),
        schema_changes=schema_changes,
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


async def _read_graph(db: InfrahubDatabase, default_branch: Branch, changed: ChangedBranch) -> StoredGraph:
    results = await db.execute_query(query="MATCH (n) RETURN count(n) AS nbr_vertices", name="test_count_vertices")
    return StoredGraph(
        edges={
            branch_name: await read_edges(db=db, branch_name=branch_name)
            for branch_name in (
                default_branch.name,
                changed.branch.name,
                changed.other_branch.name,
                GLOBAL_BRANCH_NAME,
            )
        },
        nbr_vertices=results[0]["nbr_vertices"],
    )


async def _rebase_in_steps(
    db: InfrahubDatabase,
    default_branch: Branch,
    changed: ChangedBranch,
    schema_changes: Sequence[SchemaChangeOfDefaultBranch],
) -> MovedBranch:
    """Move the branch to a new rebase time, run one step for each schema change, and create the nodes of other users.

    The first schema change changes the kind of an attribute, and adds a `NumberPool` attribute and a branch-agnostic
    attribute. The second one renames a kind.
    """
    branch = changed.branch
    registry.schema.set_schema_branch(name=branch.name, schema=changed.schema_of_the_branch.duplicate())
    previous_branched_from = Timestamp(branch.get_branched_from())
    before_the_move = await _read_graph(db=db, default_branch=default_branch, changed=changed)
    rebase_at = Timestamp()
    await _move_branch(db=db, default_branch=default_branch, changed=changed, rebase_at=rebase_at)
    after_the_move = await _read_graph(db=db, default_branch=default_branch, changed=changed)

    await _create(db=db, branch=default_branch, kind=BEACON_KIND, name=f"beacon-{rebase_at.to_string()}")
    for other in (default_branch, changed.other_branch):
        await _create(db=db, branch=other, kind=GROUP_KIND, name=f"of-another-user-on-{other.name}", at=rebase_at)
    after_the_other_writes = await _read_graph(db=db, default_branch=default_branch, changed=changed)

    step_timestamps: list[Timestamp] = []
    for schema_change in schema_changes:
        step_timestamps.append(
            await _run_step(
                db=db, branch=branch, schema_change=schema_change, operation_ats=[rebase_at, *step_timestamps]
            )
        )
    return MovedBranch(
        changed=changed,
        default_branch=default_branch,
        previous_branched_from=previous_branched_from,
        rebase_at=rebase_at,
        step_timestamps=step_timestamps,
        before_the_move=before_the_move,
        after_the_move=after_the_move,
        before_the_other_writes=after_the_move,
        after_the_other_writes=after_the_other_writes,
    )


def _build_reverter(db: InfrahubDatabase, branch: Branch) -> RebaseGraphReverter:
    return RebaseGraphReverter(
        rollbacker=GraphRollbacker(db=db),
        graph_rebaser=BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE),
        branch=branch,
    )


class RestoreStoppedError(Exception):
    """The error of a restore of the start times whose statement was terminated."""


class StoppingRestoreGraphRebaser(BranchGraphRebaser):
    """A graph rebaser whose restore of the start times stops once its first batch has committed."""

    async def restore(self, *, branch: Branch) -> int:
        await stop_restore_after_its_first_batch(db=self.db, branch=branch)
        raise RestoreStoppedError(f"The restore of the start times of branch '{branch.name}' stopped")


@dataclass(frozen=True)
class StoppedRevertCase:
    name: str
    nbr_queries_before_the_stop: int


STOPPED_REVERT_CASES = [
    StoppedRevertCase(name="before_the_delete_of_the_edges_of_the_steps", nbr_queries_before_the_stop=1),
    StoppedRevertCase(name="before_the_edges_that_end_at_the_rebase_time_open", nbr_queries_before_the_stop=3),
    StoppedRevertCase(name="before_the_delete_of_the_edges_of_the_rebase_time", nbr_queries_before_the_stop=4),
]


class TestRevertOfARebase:
    """Each test rebases the same branch and reverts the rebase, so the next test starts from the graph that it left."""

    @pytest.fixture(scope="class")
    async def changed(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> ChangedBranch:
        registry.node[InfrahubKind.NUMBERPOOL] = CoreNumberPool
        return await _change_both_sides(db=db, default_branch=default_branch_scope_class)

    async def _assert_graph_is_reverted(self, db: InfrahubDatabase, rebase: MovedBranch) -> None:
        """Assert that the graph is the one from before the rebase, with the nodes that other users created since."""
        reverted = await rebase.read_graph(db=db)
        assert reverted == rebase.with_writes_of_other_users(rebase.before_the_move)
        for branch_name in (rebase.branch.name, GLOBAL_BRANCH_NAME):
            for at in (rebase.rebase_at, *rebase.step_timestamps):
                assert reverted.edges_that_start_at(at=at, branch_name=branch_name) == []
                assert reverted.edges_that_end_at(at=at, branch_name=branch_name) == []

        rebase.branch.branched_from = rebase.previous_branched_from.to_string()
        await rebase.branch.save(db=db)
        for owner_list in rebase.changed.owner_lists_of_the_branch:
            assert await read_owners(db=db, branch=rebase.branch, node_id=owner_list.node_uuid) == owner_list.owner_ids
        await verify_graph(db=db)

    async def test_revert_removes_the_writes_of_the_rebase_and_keeps_those_of_other_users(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed: ChangedBranch
    ) -> None:
        rebase = await _rebase_in_steps(
            db=db, default_branch=default_branch_scope_class, changed=changed, schema_changes=changed.schema_changes
        )
        first_step_at, second_step_at = rebase.step_timestamps
        graph = await rebase.read_graph(db=db)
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
        assert _types_and_statuses(graph.edges_that_end_at(at=rebase.rebase_at, branch_name=GLOBAL_BRANCH_NAME)) == {
            (DatabaseEdgeType.HAS_ATTRIBUTE, "active"),
            (DatabaseEdgeType.HAS_VALUE, "active"),
            (DatabaseEdgeType.IS_PROTECTED, "active"),
        }
        assert [
            len(graph.edges_that_start_at(at=rebase.rebase_at, branch_name=branch_name))
            for branch_name in (default_branch_scope_class.name, changed.other_branch.name)
        ] == [10, 10]

        await _build_reverter(db=db, branch=rebase.branch).revert(
            started_at=rebase.rebase_at, step_timestamps=rebase.step_timestamps
        )

        await self._assert_graph_is_reverted(db=db, rebase=rebase)

    async def test_revert_of_a_rebase_with_no_step(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed: ChangedBranch
    ) -> None:
        rebase = await _rebase_in_steps(
            db=db, default_branch=default_branch_scope_class, changed=changed, schema_changes=[]
        )

        await _build_reverter(db=db, branch=rebase.branch).revert(started_at=rebase.rebase_at, step_timestamps=[])

        await self._assert_graph_is_reverted(db=db, rebase=rebase)

    async def test_restore_that_fails_leaves_the_edges_at_the_rebase_time_until_a_second_revert(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed: ChangedBranch
    ) -> None:
        rebase = await _rebase_in_steps(
            db=db, default_branch=default_branch_scope_class, changed=changed, schema_changes=changed.schema_changes
        )
        branch_name = rebase.branch.name
        reverter = RebaseGraphReverter(
            rollbacker=GraphRollbacker(db=db),
            graph_rebaser=StoppingRestoreGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE),
            branch=rebase.branch,
        )

        with pytest.raises(
            RestoreStoppedError, match=rf"^The restore of the start times of branch '{branch_name}' stopped$"
        ):
            await reverter.revert(started_at=rebase.rebase_at, step_timestamps=rebase.step_timestamps)

        stopped = await rebase.read_graph(db=db)
        expected = rebase.with_writes_of_other_users(rebase.after_the_move)
        edges_before = rebase.before_the_move.edges[branch_name]
        edges_after_the_move = expected.edges.pop(branch_name)
        edges = stopped.edges.pop(branch_name)
        assert stopped == expected
        restored_ids = {edge_id for edge_id, edge in edges.items() if edge != edges_after_the_move[edge_id]}
        assert len(restored_ids) == NBR_EDGES_OF_THE_FIRST_BATCH
        assert edges == edges_after_the_move | {edge_id: edges_before[edge_id] for edge_id in restored_ids}

        await _build_reverter(db=db, branch=rebase.branch).revert(
            started_at=rebase.rebase_at, step_timestamps=rebase.step_timestamps
        )

        await self._assert_graph_is_reverted(db=db, rebase=rebase)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STOPPED_REVERT_CASES])
    async def test_second_revert_completes_a_revert_that_stopped(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed: ChangedBranch,
        case: StoppedRevertCase,
    ) -> None:
        rebase = await _rebase_in_steps(
            db=db, default_branch=default_branch_scope_class, changed=changed, schema_changes=changed.schema_changes
        )
        stopping_db = StoppingQueryInfrahubDatabase.after_queries(db=db, nbr_queries=case.nbr_queries_before_the_stop)
        with pytest.raises(InjectedQueryError, match=r"^The database stopped before query '[\w-]+'$"):
            await _build_reverter(db=stopping_db, branch=rebase.branch).revert(
                started_at=rebase.rebase_at, step_timestamps=rebase.step_timestamps
            )
        assert await rebase.read_graph(db=db) != rebase.with_writes_of_other_users(rebase.before_the_move)

        await _build_reverter(db=db, branch=rebase.branch).revert(
            started_at=rebase.rebase_at, step_timestamps=rebase.step_timestamps
        )

        await self._assert_graph_is_reverted(db=db, rebase=rebase)
