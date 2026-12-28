"""The two node sets of a rebase: the nodes that the branch changed, and the nodes created after the branch was."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.node_scope import MigrationNodeScopeResolver
from infrahub.core.node import Node
from infrahub.core.rebase.constants import REBASE_EDGE_BATCH_SIZE
from infrahub.core.rebase.graph_rebaser import BranchGraphRebaser
from infrahub.core.rebase.scope_resolver import RebaseScopeResolver
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.dependencies.registry import get_component_registry
from tests.helpers.branch_edges import has_end_time, read_edges
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_RETIREMENT_SCHEMA, BEACON_KIND, GADGET_KIND

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, name: str) -> str:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, name=name)
    await node.save(db=db)
    return node.id


async def _rename(db: InfrahubDatabase, branch: Branch, node_id: str, name: str) -> None:
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    node.get_attribute(name="name").value = name
    await node.save(db=db)


@dataclass(frozen=True)
class ChangedBranch:
    branch: Branch
    branched_from: Timestamp
    """The `branched_from` of the branch from before the rebase."""

    rebase_at: Timestamp
    node_ids: dict[str, str]
    """The ID of each node, by the name that says which side created it or changed it."""

    def ids_of(self, *names: str) -> list[str]:
        return sorted(self.node_ids[name] for name in names)


class TestNodeSetsOfARebase:
    """The tests run in order on one branch: the second one moves the branch to the rebase time."""

    @pytest.fixture(scope="class")
    async def scope_resolver(self, db: InfrahubDatabase, changed_branch: ChangedBranch) -> RebaseScopeResolver:
        return RebaseScopeResolver(
            scope_resolver=MigrationNodeScopeResolver(
                db=db,
                diff_repository=await get_component_registry().get_component(
                    DiffRepository, db=db, branch=changed_branch.branch
                ),
            ),
            branched_from=changed_branch.branched_from,
        )

    @pytest.fixture(scope="class")
    async def changed_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> ChangedBranch:
        """Create nodes before and after a branch is created, change some on each side, and update the diff of the branch."""
        main = default_branch_scope_class
        registry.schema.register_schema(schema=AGNOSTIC_RETIREMENT_SCHEMA, branch=main.name)
        node_ids = {
            name: await _create(db=db, branch=main, kind=GADGET_KIND, name=name)
            for name in ("changed_on_the_branch", "changed_on_the_default_branch", "changed_on_neither_side")
        }
        branch = await create_branch(db=db, branch_name="changed-nodes")

        node_ids["created_on_the_branch"] = await _create(db=db, branch=branch, kind=GADGET_KIND, name="new-on-branch")
        await _rename(db=db, branch=branch, node_id=node_ids["changed_on_the_branch"], name="renamed-on-branch")
        await _rename(db=db, branch=main, node_id=node_ids["changed_on_the_default_branch"], name="renamed-on-main")
        node_ids["created_on_the_default_branch"] = await _create(
            db=db, branch=main, kind=GADGET_KIND, name="new-on-main"
        )
        node_ids["created_on_the_global_branch"] = await _create(
            db=db, branch=main, kind=BEACON_KIND, name="new-beacon"
        )
        node_ids["created_on_the_global_branch_from_the_branch"] = await _create(
            db=db, branch=branch, kind=BEACON_KIND, name="new-beacon-from-branch"
        )

        coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=branch)
        diff = await coordinator.update_branch_diff(base_branch=main, diff_branch=branch)
        return ChangedBranch(
            branch=branch,
            branched_from=Timestamp(branch.get_branched_from()),
            rebase_at=diff.to_time,
            node_ids=node_ids,
        )

    async def test_sets_before_the_branch_moves(
        self, default_branch_scope_class: Branch, changed_branch: ChangedBranch, scope_resolver: RebaseScopeResolver
    ) -> None:
        await self._assert_sets(
            changed_branch=changed_branch, default_branch=default_branch_scope_class, scope_resolver=scope_resolver
        )

    async def test_sets_are_the_same_after_the_branch_moves(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branch: ChangedBranch,
        scope_resolver: RebaseScopeResolver,
    ) -> None:
        edges = await read_edges(db=db, branch_name=changed_branch.branch.name)
        nbr_open_edges = len([edge for edge in edges.values() if not has_end_time(edge)])

        nbr_edges_moved = await BranchGraphRebaser(db=db, batch_size=REBASE_EDGE_BATCH_SIZE).move(
            branch=changed_branch.branch, at=changed_branch.rebase_at
        )
        changed_branch.branch.branched_from = changed_branch.rebase_at.to_string()
        await changed_branch.branch.save(db=db)
        assert nbr_edges_moved == nbr_open_edges > 0

        await self._assert_sets(
            changed_branch=changed_branch, default_branch=default_branch_scope_class, scope_resolver=scope_resolver
        )
        await verify_graph(db=db)

    async def test_sets_are_the_same_after_a_diff_update_of_the_moved_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_branch: ChangedBranch,
        scope_resolver: RebaseScopeResolver,
    ) -> None:
        coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=changed_branch.branch)
        diff = await coordinator.update_branch_diff(
            base_branch=default_branch_scope_class, diff_branch=changed_branch.branch
        )
        assert diff.from_time == changed_branch.rebase_at

        await self._assert_sets(
            changed_branch=changed_branch, default_branch=default_branch_scope_class, scope_resolver=scope_resolver
        )

    async def _assert_sets(
        self, changed_branch: ChangedBranch, default_branch: Branch, scope_resolver: RebaseScopeResolver
    ) -> None:
        changed_on_the_branch, created_after_the_branch = scope_resolver.merge_scopes(
            branch=changed_branch.branch, default_branch=default_branch, at=changed_branch.rebase_at
        )
        assert await scope_resolver.resolve(scope=changed_on_the_branch) == changed_branch.ids_of(
            "created_on_the_branch", "changed_on_the_branch"
        )
        assert await scope_resolver.resolve(scope=created_after_the_branch) == changed_branch.ids_of(
            "created_on_the_default_branch",
            "created_on_the_global_branch",
            "created_on_the_global_branch_from_the_branch",
        )
