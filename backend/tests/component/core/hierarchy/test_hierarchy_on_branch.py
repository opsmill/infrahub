"""Ancestors and descendants that a user branch and the default branch read after one of the two changed the tree."""

from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind, RelationshipHierarchyDirection
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.node import NodeGetHierarchyQuery
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase

ANCESTORS = RelationshipHierarchyDirection.ANCESTORS
DESCENDANTS = RelationshipHierarchyDirection.DESCENDANTS

NodesByName = dict[str, list[str]]

TREE = (
    ("root", None),
    ("other-root", None),
    ("moved", "root"),
    ("moved-child", "moved"),
    ("moved-grandchild", "moved-child"),
    ("detached", "root"),
    ("detached-child", "detached"),
    ("deleted", "root"),
    ("deleted-child", "deleted"),
    ("reattached", "root"),
    ("reattached-child", "reattached"),
)
"""Each node with its parent, before the changes."""

DESCENDANTS_BEFORE: NodesByName = {
    "root": [
        "deleted",
        "deleted-child",
        "detached",
        "detached-child",
        "moved",
        "moved-child",
        "moved-grandchild",
        "reattached",
        "reattached-child",
    ],
    "other-root": [],
    "moved": ["moved-child", "moved-grandchild"],
    "moved-child": ["moved-grandchild"],
    "moved-grandchild": [],
    "detached": ["detached-child"],
    "detached-child": [],
    "deleted": ["deleted-child"],
    "deleted-child": [],
    "reattached": ["reattached-child"],
    "reattached-child": [],
}
DESCENDANTS_AFTER: NodesByName = DESCENDANTS_BEFORE | {
    "root": ["added", "reattached", "reattached-child"],
    "other-root": ["moved", "moved-child", "moved-grandchild"],
    "deleted": [],
}
ANCESTORS_BEFORE: NodesByName = {
    "root": [],
    "other-root": [],
    "moved": ["root"],
    "moved-child": ["moved", "root"],
    "moved-grandchild": ["moved", "moved-child", "root"],
    "detached": ["root"],
    "detached-child": ["detached", "root"],
    "deleted": ["root"],
    "deleted-child": ["deleted", "root"],
    "reattached": ["root"],
    "reattached-child": ["reattached", "root"],
}
ANCESTORS_AFTER: NodesByName = ANCESTORS_BEFORE | {
    "moved": ["other-root"],
    "moved-child": ["moved", "other-root"],
    "moved-grandchild": ["moved", "moved-child", "other-root"],
    "detached": [],
    "detached-child": ["detached"],
    "deleted": [],
    "deleted-child": [],
}


@dataclass
class ChangedTree:
    changed_branch: Branch
    other_branch: Branch
    ids_by_name: dict[str, str]

    @property
    def names_by_id(self) -> dict[str, str]:
        return {node_id: name for name, node_id in self.ids_by_name.items()}


async def _create_tree(db: InfrahubDatabase, branch: Branch, prefix: str) -> dict[str, str]:
    ids_by_name: dict[str, str] = {}
    for name, parent in TREE:
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP, branch=branch)
        await group.new(db=db, name=f"{prefix}-{name}", parent=ids_by_name[parent] if parent else None)
        await group.save(db=db)
        ids_by_name[name] = group.id
    return ids_by_name


async def _set_parent(db: InfrahubDatabase, branch: Branch, node_id: str, parent_id: str | None) -> None:
    group = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    await group.get_relationship("parent").update(db=db, data=parent_id)
    await group.save(db=db)


async def _change_tree(db: InfrahubDatabase, branch: Branch, prefix: str, ids_by_name: dict[str, str]) -> None:
    root_id = ids_by_name["root"]
    await _set_parent(db=db, branch=branch, node_id=ids_by_name["moved"], parent_id=ids_by_name["other-root"])
    await _set_parent(db=db, branch=branch, node_id=ids_by_name["detached"], parent_id=None)
    await _set_parent(db=db, branch=branch, node_id=ids_by_name["reattached"], parent_id=None)
    await _set_parent(db=db, branch=branch, node_id=ids_by_name["reattached"], parent_id=root_id)
    deleted = await NodeManager.get_one(db=db, id=ids_by_name["deleted"], branch=branch, raise_on_error=True)
    await deleted.delete(db=db)
    added = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP, branch=branch)
    await added.new(db=db, name=f"{prefix}-added", parent=root_id)
    await added.save(db=db)
    ids_by_name["added"] = added.id


class TestHierarchyAfterChangesOnOneBranch:
    @pytest.fixture(scope="class")
    async def changed_trees(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, ChangedTree]:
        """Two equal trees: after the user branch exists, it changes one of them and the default branch the other one."""
        prefixes = ("user", "default")
        ids_by_prefix = {
            prefix: await _create_tree(db=db, branch=default_branch_scope_class, prefix=prefix) for prefix in prefixes
        }
        user_branch = await create_branch(db=db, branch_name="user-branch")
        trees = {
            "user": ChangedTree(
                changed_branch=user_branch, other_branch=default_branch_scope_class, ids_by_name=ids_by_prefix["user"]
            ),
            "default": ChangedTree(
                changed_branch=default_branch_scope_class,
                other_branch=user_branch,
                ids_by_name=ids_by_prefix["default"],
            ),
        }
        for prefix, tree in trees.items():
            await _change_tree(db=db, branch=tree.changed_branch, prefix=prefix, ids_by_name=tree.ids_by_name)
        return trees

    async def _read_relatives(
        self, db: InfrahubDatabase, branch: Branch, direction: RelationshipHierarchyDirection, tree: ChangedTree
    ) -> NodesByName:
        """Read the relatives of every node of the tree that existed before the changes, with one query."""
        ids = [tree.ids_by_name[name] for name, _ in TREE]
        relatives = await NodeManager.query_hierarchies(
            db=db,
            ids=ids,
            direction=direction,
            node_schema=db.schema.get_node_schema(name=InfrahubKind.STANDARDGROUP, branch=branch),
            filters={},
            branch=branch,
        )
        names_by_id = tree.names_by_id
        return {
            names_by_id[node_id]: sorted(names_by_id[relative.id] for relative in nodes)
            for node_id, nodes in relatives.items()
        }

    @pytest.mark.parametrize("changed_by", ["user", "default"])
    @pytest.mark.parametrize(
        ("direction", "before", "after"),
        [
            pytest.param(DESCENDANTS, DESCENDANTS_BEFORE, DESCENDANTS_AFTER, id="descendants"),
            pytest.param(ANCESTORS, ANCESTORS_BEFORE, ANCESTORS_AFTER, id="ancestors"),
        ],
    )
    async def test_only_the_changed_branch_reads_the_changes(
        self,
        db: InfrahubDatabase,
        changed_trees: dict[str, ChangedTree],
        changed_by: str,
        direction: RelationshipHierarchyDirection,
        before: NodesByName,
        after: NodesByName,
    ) -> None:
        tree = changed_trees[changed_by]

        assert await self._read_relatives(db=db, branch=tree.changed_branch, direction=direction, tree=tree) == after
        assert await self._read_relatives(db=db, branch=tree.other_branch, direction=direction, tree=tree) == before

    async def test_count_includes_each_descendant_once(
        self, db: InfrahubDatabase, changed_trees: dict[str, ChangedTree]
    ) -> None:
        """A node whose parent was removed and set again has several paths to the root."""
        tree = changed_trees["user"]

        count = await NodeManager.count_hierarchy(
            db=db,
            id=tree.ids_by_name["root"],
            direction=DESCENDANTS,
            node_schema=db.schema.get_node_schema(name=InfrahubKind.STANDARDGROUP, branch=tree.changed_branch),
            filters={},
            branch=tree.changed_branch,
        )

        assert count == 3

    @pytest.mark.parametrize(
        "filters",
        [
            pytest.param({}, id="without_filter"),
            pytest.param({"ancestors__group_type__value": "default"}, id="with_value_filter"),
        ],
    )
    async def test_hierarchical_ordering_returns_the_nearest_ancestor_first(
        self, db: InfrahubDatabase, changed_trees: dict[str, ChangedTree], filters: dict[str, str]
    ) -> None:
        tree = changed_trees["user"]
        query = await NodeGetHierarchyQuery.init(
            db=db,
            branch=tree.changed_branch,
            direction=ANCESTORS,
            node_id=tree.ids_by_name["moved-grandchild"],
            node_schema=db.schema.get_node_schema(name=InfrahubKind.STANDARDGROUP, branch=tree.changed_branch),
            filters=filters,
            hierarchical_ordering=True,
        )

        await query.execute(db=db)

        assert [tree.names_by_id[peer_id] for peer_id in query.get_peer_ids()] == ["moved-child", "moved", "other-root"]

    async def test_hierarchical_ordering_after_two_moves_on_the_way_to_an_ancestor(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changed_trees: dict[str, ChangedTree]
    ) -> None:
        """The nearer ancestor comes first, also when an ancestor was closer through a parent that the branch replaced."""
        ids_by_name: dict[str, str] = {}
        parent: str | None = None
        for name in ("farthest", "middle", "nearest", "sibling", "former-parent", "node"):
            group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP, branch=default_branch_scope_class)
            await group.new(db=db, name=f"two-moves-{name}", parent=ids_by_name[parent] if parent else None)
            await group.save(db=db)
            ids_by_name[name] = group.id
            parent = name
        branch = await create_branch(db=db, branch_name="two-moves")
        await _set_parent(db=db, branch=branch, node_id=ids_by_name["former-parent"], parent_id=ids_by_name["farthest"])
        await _set_parent(db=db, branch=branch, node_id=ids_by_name["node"], parent_id=ids_by_name["nearest"])
        query = await NodeGetHierarchyQuery.init(
            db=db,
            branch=branch,
            direction=ANCESTORS,
            node_id=ids_by_name["node"],
            node_schema=db.schema.get_node_schema(name=InfrahubKind.STANDARDGROUP, branch=branch),
            hierarchical_ordering=True,
        )

        await query.execute(db=db)

        names_by_id = {node_id: name for name, node_id in ids_by_name.items()}
        assert [names_by_id[peer_id] for peer_id in query.get_peer_ids()] == ["nearest", "middle", "farthest"]

    async def test_user_branch_expands_the_tree_once(
        self, db: InfrahubDatabase, changed_trees: dict[str, ChangedTree]
    ) -> None:
        """A second expansion in the plan would read the tree again for each descendant that the first one finds."""
        tree = changed_trees["user"]
        query = await NodeGetHierarchyQuery.init(
            db=db,
            branch=tree.changed_branch,
            direction=DESCENDANTS,
            node_id=tree.ids_by_name["root"],
            node_schema=db.schema.get_node_schema(name=InfrahubKind.STANDARDGROUP, branch=tree.changed_branch),
        )

        _, metadata = await db.execute_query_with_metadata(
            query="EXPLAIN\n" + query.get_query(), params=query.params, name=f"explain_{query.name}"
        )

        expansions = [name for name in _operator_names(metadata["plan"]) if "VarLengthExpand" in name]
        assert len(expansions) == 1, expansions


def _operator_names(plan: dict[str, Any]) -> list[str]:
    return [plan["operatorType"]] + [name for child in plan.get("children", []) for name in _operator_names(child)]
