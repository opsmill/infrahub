"""The rebase and the merge of a branch that changed a node of a kind that the default branch then removed.

Each case uses a node and a branch of its own, after the same schema changes of the default branch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import MergeRefusedError, ValidationError
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.agnostic_edges import TEST_ACTOR_ID
from tests.helpers.ownership import add_node
from tests.helpers.schema_load import kind_definition, schema_file, store_default_branch_schema

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

HOLDER_KIND = "TestingHolder"
KIND_WITH_A_PEER = "TestingMounted"
KIND_WITHOUT_RELATIONSHIP = "TestingLoose"
REMOVED_KINDS = (KIND_WITH_A_PEER, KIND_WITHOUT_RELATIONSHIP)
OPERATIONS = ("rebase", "merge")

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
HOLDER: dict[str, Any] = {"name": "holder", "peer": HOLDER_KIND, "cardinality": "one", "optional": True}


@dataclass(frozen=True)
class ChangedNode:
    """A node that its branch changed from `red` to `green`, and whose kind the default branch then removed."""

    branch: Branch
    node_id: str


def _removable_kinds_file(**properties: Any) -> dict[str, Any]:
    return schema_file(
        kind_definition("Holder", attributes=[NAME]),
        kind_definition("Mounted", attributes=[NAME, COLOR], relationships=[HOLDER], **properties),
        kind_definition("Loose", attributes=[NAME, COLOR], **properties),
    )


async def _change_node_on_a_new_branch(db: InfrahubDatabase, kind: str, branch_name: str, **peers: Any) -> ChangedNode:
    node = await add_node(db=db, kind=kind, name=branch_name, color="red", **peers)
    branch = await create_branch(branch_name=branch_name, db=db)
    on_branch = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
    on_branch.get_attribute("color").value = "green"
    await on_branch.save(db=db)
    return ChangedNode(branch=branch, node_id=node.id)


async def _conflict_paths(db: InfrahubDatabase, branch: Branch) -> list[str]:
    """Return the path of each conflict that the stored diff of the branch holds."""
    diff_repository = await get_component_registry().get_component(DiffRepository, db=db, branch=branch)
    return [
        path
        async for path, _ in diff_repository.get_all_conflicts_for_diff(
            diff_branch_name=branch.name, tracking_id=BranchTrackingId(name=branch.name)
        )
    ]


async def _assert_refused_for_the_node_only(db: InfrahubDatabase, changed: ChangedNode) -> None:
    """Check that the stored diff holds one conflict, on the node, and that the branch is as it was."""
    assert await _conflict_paths(db=db, branch=changed.branch) == [f"data/{changed.node_id}"]

    stored = await Branch.get_by_name(db=db, name=changed.branch.name)
    assert stored.status == BranchStatus.OPEN
    assert stored.branched_from == changed.branch.branched_from
    node = await NodeManager.get_one(db=db, id=changed.node_id, branch=stored, raise_on_error=True)
    assert node.get_attribute("color").value == "green"


class TestChangedNodeOfARemovedKind:
    @pytest.fixture(scope="class")
    async def changed_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[tuple[str, str], ChangedNode]:
        """One changed node for each operation and kind, after the default branch removed both kinds."""
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await load_schema_file(db=db, branch=default_branch_scope_class, schema_file=_removable_kinds_file())
        holder = await add_node(db=db, kind=HOLDER_KIND, name="holder")
        peers_by_kind: dict[str, dict[str, Any]] = {
            KIND_WITH_A_PEER: {"holder": holder},
            KIND_WITHOUT_RELATIONSHIP: {},
        }
        changed_nodes = {
            (operation, kind): await _change_node_on_a_new_branch(
                db=db, kind=kind, branch_name=f"{operation}-{kind.lower()}", **peers
            )
            for operation in OPERATIONS
            for kind, peers in peers_by_kind.items()
        }
        await load_schema_file(
            db=db, branch=default_branch_scope_class, schema_file=_removable_kinds_file(state="absent")
        )
        default_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        assert [kind for kind in REMOVED_KINDS if default_schema.has(name=kind)] == []
        return changed_nodes

    @pytest.mark.parametrize("kind", REMOVED_KINDS)
    async def test_a_rebase_is_refused_for_the_conflict_on_the_node(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dependency_provider: Provider,
        changed_nodes: dict[tuple[str, str], ChangedNode],
        kind: str,
    ) -> None:
        changed = changed_nodes["rebase", kind]

        with pytest.raises(ValidationError) as refusal:
            await rebase_branch(
                db=db,
                default_branch=default_branch_scope_class,
                branch=changed.branch,
                dependency_provider=dependency_provider,
            )

        assert str(refusal.value) == (
            f"Branch {changed.branch.name} contains conflicts with the default branch that must be addressed before"
            f" rebasing. Update the data so that both branches agree on these conflicts: data/{changed.node_id}."
        )
        await _assert_refused_for_the_node_only(db=db, changed=changed)

    @pytest.mark.parametrize("kind", REMOVED_KINDS)
    async def test_a_merge_is_refused_for_the_conflict_on_the_node(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dependency_provider: Provider,
        changed_nodes: dict[tuple[str, str], ChangedNode],
        kind: str,
    ) -> None:
        changed = changed_nodes["merge", kind]

        with pytest.raises(
            MergeRefusedError, match=f"Branch {changed.branch.name} contains conflicts with the default branch"
        ):
            await merge_branch(
                db=db,
                branch=changed.branch,
                default_branch=default_branch_scope_class,
                dependency_provider=dependency_provider,
                user_id=TEST_ACTOR_ID,
            )

        await _assert_refused_for_the_node_only(db=db, changed=changed)

    async def test_the_diff_of_an_open_proposed_change_has_no_conflict_once_both_branches_removed_the_kind(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changed_nodes: dict[tuple[str, str], ChangedNode],
    ) -> None:
        changed = changed_nodes["rebase", KIND_WITH_A_PEER]
        on_branch = await NodeManager.get_one(db=db, id=changed.node_id, branch=changed.branch, raise_on_error=True)
        await on_branch.get_relationship("holder").update(db=db, data=None)
        await on_branch.save(db=db)
        await add_node(
            db=db,
            kind=InfrahubKind.PROPOSEDCHANGE,
            name="removed-kind",
            source_branch=changed.branch.name,
            destination_branch=default_branch_scope_class.name,
        )
        coordinator = await get_component_registry().get_component(DiffCoordinator, db=db, branch=changed.branch)
        await coordinator.update_branch_diff(base_branch=default_branch_scope_class, diff_branch=changed.branch)
        assert f"data/{changed.node_id}" in await _conflict_paths(db=db, branch=changed.branch)

        await load_schema_file(db=db, branch=changed.branch, schema_file=_removable_kinds_file(state="absent"))
        await coordinator.update_branch_diff(base_branch=default_branch_scope_class, diff_branch=changed.branch)

        assert await _conflict_paths(db=db, branch=changed.branch) == []
