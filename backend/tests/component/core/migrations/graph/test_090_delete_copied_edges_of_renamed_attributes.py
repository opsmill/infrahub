"""The upgrade of attributes to which an earlier release copied an inherited value, flag, owner or source at a rename."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph.m087_prepare_owners_and_sources import Migration087
from infrahub.core.migrations.graph.m090_delete_copied_edges_of_renamed_attributes import (
    MAX_NODES_PER_TRANSACTION,
    Migration090,
    RenamedAttributes,
    RenamedSchemaAttributesQuery,
    TiedAttributeEdges,
    TiedAttributeEdgesQuery,
)
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.ownership.models import HolderKey, HolderVertex
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.agnostic_edges import TEST_ACTOR_ID
from tests.helpers.ownership import add_node, create_groups, read_owners
from tests.helpers.schema_load import renamed_attribute, schema_file, store_default_branch_schema

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.shared import MigrationResult
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

NAMESPACE = "Testing"
WIDGET_KIND = "TestingWidget"
GADGET_KIND = "TestingGadget"
GIZMO_KIND = "TestingGizmo"
SPROCKET_KIND = "TestingSprocket"
BRANCH_NAME = "renamed-attributes"
LATER_BRANCH_NAME = "created-after-the-merge"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SHAPE: dict[str, Any] = {"name": "shape", "kind": "Text", "optional": True}
LOCAL_COLOR: dict[str, Any] = {**COLOR, "branch": "local"}
VALUE = DatabaseEdgeType.HAS_VALUE.value
FLAG = DatabaseEdgeType.IS_PROTECTED.value
BOTH_VALUES_AND_FLAGS = {VALUE: ["green", "red"], FLAG: [False, True]}
VALUE_AND_FLAG_OF_THE_BRANCH = {VALUE: ["green"], FLAG: [True]}

# The rename of an earlier release also copied the edges that the branch inherits, with the properties of its own edge.
COPY_INHERITED_EDGES = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(attr:Attribute {name: $attribute})
MATCH (attr)-[value_edge:HAS_VALUE {branch: $branch, status: "active"}]->()
MATCH (attr)-[flag_edge:IS_PROTECTED {branch: $branch, status: "active"}]->()
WITH attr, value_edge, flag_edge
LIMIT 1
CALL (attr, value_edge) {
    UNWIND $values AS value
    MATCH (inherited_value:AttributeValue {value: value})
    WITH attr, value_edge, value, head(collect(inherited_value)) AS inherited_value
    CREATE (attr)-[copied_value:HAS_VALUE]->(inherited_value)
    SET copied_value = properties(value_edge)
}
WITH attr, flag_edge
CALL (attr, flag_edge) {
    UNWIND $flags AS flag
    MATCH (inherited_flag:Boolean {value: flag})
    WITH attr, flag_edge, flag, head(collect(inherited_flag)) AS inherited_flag
    CREATE (attr)-[copied_flag:IS_PROTECTED]->(inherited_flag)
    SET copied_flag = properties(flag_edge)
}
"""
# A value that the default branch held on the attribute before the branch started.
ADD_ENDED_DEFAULT_BRANCH_VALUE = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(attr:Attribute {name: $attribute})
MATCH (attr)-[edge:HAS_VALUE {branch: $branch, status: "active"}]->()
MATCH (earlier:AttributeValue {value: $value})
WITH attr, edge, earlier
LIMIT 1
CREATE (attr)-[:HAS_VALUE {
    branch: $branch, branch_level: edge.branch_level, status: "active", from: edge.from, to: edge.from
}]->(earlier)
"""
# An owner edge and a source edge as an earlier release wrote them: a write on a branch added no `deleted` edge over
# the inherited edge.
ADD_OWNER_AND_SOURCE = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(attr:Attribute {name: $attribute})
MATCH (peer:Node {uuid: $peer_id})
WITH attr, peer
LIMIT 1
CREATE (attr)-[:HAS_OWNER {branch: $branch, branch_level: $branch_level, status: "active", from: $at}]->(peer)
CREATE (attr)-[:HAS_SOURCE {branch: $branch, branch_level: $branch_level, status: "active", from: $at}]->(peer)
"""
ACTIVE_EDGES = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(:Attribute {name: $attribute})
    -[edge:HAS_VALUE|IS_PROTECTED {branch: $branch}]->(peer)
WHERE edge.status = "active" AND edge.to IS NULL
WITH DISTINCT edge, peer
RETURN type(edge) AS edge_type, collect(peer.value) AS values
"""


@dataclass(frozen=True)
class RenamedOnBranchCase:
    name: str
    """The name of the case, which is also the name of its branch."""

    names_on_branch: tuple[str, ...]
    """The names that the branch gave to `color`, in the order of its renames."""

    is_shape_renamed: bool = False
    is_rebased_before_the_upgrade: bool = False
    has_replaced_owner: bool = False

    @property
    def attribute(self) -> str:
        return self.names_on_branch[-1]


RENAMED_ONCE = RenamedOnBranchCase(name="renamed-once", names_on_branch=("paint",), has_replaced_owner=True)
REBASED_AFTER_THE_UPGRADE = RenamedOnBranchCase(name="rebased-after-the-upgrade", names_on_branch=("paint",))
RENAMED_ON_BRANCH_CASES: list[RenamedOnBranchCase] = [
    RENAMED_ONCE,
    RenamedOnBranchCase(name="renamed-twice", names_on_branch=("paint", "tint")),
    RenamedOnBranchCase(
        name="rebased-before-the-upgrade", names_on_branch=("paint",), is_rebased_before_the_upgrade=True
    ),
    REBASED_AFTER_THE_UPGRADE,
    # The inherited value of `shape` is the value that the branch gave to `color`.
    RenamedOnBranchCase(name="renamed-with-shape", names_on_branch=("paint",), is_shape_renamed=True),
]


@dataclass(frozen=True)
class MergedBranches:
    """Nodes of four kinds whose `color` was renamed before a merge, and the branches that renamed it.

    - Widget: the branch renamed `color` to `paint`. The default branch held the value of the branch on `converged`
      at an earlier time, and the branch replaced the owner and the source of `copied`.
    - Gadget: the branch renamed `color` to `paint`, then the later branch gave `paint` another value and renamed it
      to `tint`, when the default branch held two values.
    - Gizmo: the default branch renamed `color` to `paint` and set green, then the branch set red again and renamed
      `paint` to `tint`, so the vertex of `paint` held both values on the default branch.
    - Sprocket: a branch-agnostic kind whose `color` is branch-local. The default branch set green and then renamed
      `color` to `paint`, when the vertex of `color` still held red on the global branch.
    """

    default_branch: Branch
    branch: Branch
    later_branch: Branch
    widget_ids: dict[str, str]
    gadget_id: str
    gizmo_id: str
    sprocket_id: str
    group_ids: dict[str, str]


def _kind_file(kind: str, attributes: list[dict[str, Any]], branch_support: str = "aware") -> dict[str, Any]:
    """Return a schema file that holds the kind with these attributes."""
    return schema_file(
        {
            "name": kind.removeprefix(NAMESPACE),
            "namespace": NAMESPACE,
            "include_in_menu": False,
            "branch": branch_support,
            "attributes": attributes,
        }
    )


async def _active_edges(db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str) -> dict[str, list[Any]]:
    """Return the values and the protected flags that the open active edges of the branch give to the attribute."""
    rows = await db.execute_query(
        query=ACTIVE_EDGES, params={"node_id": node_id, "attribute": attribute, "branch": branch.name}
    )
    return {row["edge_type"]: sorted(row["values"]) for row in rows}


async def _read(db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str) -> tuple[str, bool]:
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    read = node.get_attribute(attribute)
    return read.value, read.is_protected


async def _add_nodes(db: InfrahubDatabase, default_branch: Branch, kind: str, names: tuple[str, ...]) -> dict[str, str]:
    """Load the kind, create nodes with a red color and a green shape, and return their IDs by name."""
    await load_schema_file(db=db, branch=default_branch, schema_file=_kind_file(kind, [NAME, COLOR, SHAPE]))
    return {name: (await add_node(db=db, kind=kind, name=name, color="red", shape="green")).id for name in names}


async def _set_value(
    db: InfrahubDatabase, branch: Branch, node_ids: Iterable[str], attribute: str, value: str, is_protected: bool
) -> None:
    for node_id in node_ids:
        node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
        node.get_attribute(attribute).value = value
        node.get_attribute(attribute).is_protected = is_protected
        await node.save(db=db)


async def _rename_color(
    db: InfrahubDatabase,
    branch: Branch,
    kind: str,
    names: tuple[str, ...],
    from_name: str = "color",
    is_shape_renamed: bool = False,
) -> None:
    """Rename `color` on the branch to each name in turn, with one schema load for each rename.

    `from_name` is the name that an earlier rename gave to `color`. The first load also renames `shape` to `outline`
    when `is_shape_renamed` is set.
    """
    shape = SHAPE
    if is_shape_renamed:
        shape = renamed_attribute(branch=branch, kind=kind, attribute=SHAPE, new_name="outline")
    current = {**COLOR, "name": from_name}
    for new_name in names:
        renamed = renamed_attribute(branch=branch, kind=kind, attribute=current, new_name=new_name)
        await load_schema_file(db=db, branch=branch, schema_file=_kind_file(kind, [NAME, renamed, shape]))
        current = {**COLOR, "name": new_name}
        shape = {**SHAPE, "name": shape["name"]}


async def _add_sprocket_with_renamed_color(db: InfrahubDatabase, default_branch: Branch) -> str:
    """Create a node of a branch-agnostic kind, give its branch-local `color` another value, and rename `color`."""
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=_kind_file(SPROCKET_KIND, [NAME, LOCAL_COLOR], branch_support="agnostic"),
    )
    sprocket_id = (await add_node(db=db, kind=SPROCKET_KIND, name="copied", color="red")).id
    await _set_value(
        db=db, branch=default_branch, node_ids=[sprocket_id], attribute="color", value="green", is_protected=False
    )
    renamed = renamed_attribute(branch=default_branch, kind=SPROCKET_KIND, attribute=LOCAL_COLOR, new_name="paint")
    await load_schema_file(
        db=db,
        branch=default_branch,
        schema_file=_kind_file(SPROCKET_KIND, [NAME, renamed], branch_support="agnostic"),
    )
    return sprocket_id


async def _copy_inherited_edges(
    db: InfrahubDatabase,
    branch: Branch,
    node_id: str,
    attribute: str,
    values: tuple[str, ...] = ("red",),
    flags: tuple[bool, ...] = (False,),
) -> None:
    await db.execute_query(
        query=COPY_INHERITED_EDGES,
        params={
            "node_id": node_id,
            "attribute": attribute,
            "branch": branch.name,
            "values": list(values),
            "flags": list(flags),
        },
    )


async def _add_owner_and_source(
    db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str, peer_id: str
) -> None:
    await db.execute_query(
        query=ADD_OWNER_AND_SOURCE,
        params={
            "node_id": node_id,
            "attribute": attribute,
            "peer_id": peer_id,
            "branch": branch.name,
            "branch_level": branch.hierarchy_level,
            "at": Timestamp().to_string(),
        },
    )


async def _owners_and_sources(
    db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str
) -> dict[str, tuple[str, ...]]:
    """Return the owners and the sources of the attribute as the branch reads them, sorted."""
    holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute=attribute)
    return {
        "owners": tuple(sorted(await read_owners(db=db, branch=branch, node_id=node_id, holder=holder) or ())),
        "sources": tuple(
            sorted(await read_owners(db=db, branch=branch, node_id=node_id, holder=holder.sources()) or ())
        ),
    }


async def _renamed_attributes(db: InfrahubDatabase) -> RenamedAttributes:
    query = RenamedSchemaAttributesQuery()
    await query.execute(db=db)
    return query.get_renamed_attributes()


async def _tied_edges(db: InfrahubDatabase) -> list[TiedAttributeEdges]:
    query = TiedAttributeEdgesQuery(
        renamed_attributes=await _renamed_attributes(db=db), batch_size=MAX_NODES_PER_TRANSACTION
    )
    await query.execute(db=db)
    return query.get_tied_edges()


async def _upgrade(db: InfrahubDatabase) -> MigrationResult:
    """Run the migration after the migration of the owners and the sources, in the order of an upgrade."""
    await Migration087().execute(migration_input=MigrationInput(db=db))
    return await Migration090().execute(migration_input=MigrationInput(db=db))


class TestRenamedAttributesOfBranches:
    """Branches that renamed `color` before the upgrade and are not merged.

    The methods run in order: the state before the upgrade, the upgrade, a second run, then a rebase.
    """

    @pytest.fixture(scope="class")
    async def node_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        """`copied` will hold the inherited edges on each branch; `control` holds what the rename writes now."""
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        return await _add_nodes(
            db=db, default_branch=default_branch_scope_class, kind=WIDGET_KIND, names=("copied", "control")
        )

    @pytest.fixture(scope="class")
    async def group_ids(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_ids: dict[str, str]
    ) -> dict[str, str]:
        """The owner of `shape` on the default branch is the owner that a branch will give to `color`."""
        group_ids = await create_groups(db=db, names=("inherited", "of-the-branch", "other"))
        for attribute, group in (("color", "inherited"), ("shape", "of-the-branch")):
            await _add_owner_and_source(
                db=db,
                branch=default_branch_scope_class,
                node_id=node_ids["copied"],
                attribute=attribute,
                peer_id=group_ids[group],
            )
        return group_ids

    @pytest.fixture(scope="class")
    async def branches(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dependency_provider_scope_class: Provider,
        node_ids: dict[str, str],
        group_ids: dict[str, str],
    ) -> dict[str, Branch]:
        """One branch for each case, by the name of the case."""
        branches: dict[str, Branch] = {}
        for case in RENAMED_ON_BRANCH_CASES:
            branch = await create_branch(branch_name=case.name, db=db)
            await _set_value(
                db=db, branch=branch, node_ids=node_ids.values(), attribute="color", value="green", is_protected=True
            )
            if case.has_replaced_owner:
                for attribute, group in (("color", "of-the-branch"), ("shape", "other")):
                    await _add_owner_and_source(
                        db=db, branch=branch, node_id=node_ids["copied"], attribute=attribute, peer_id=group_ids[group]
                    )
            await _rename_color(
                db=db,
                branch=branch,
                kind=WIDGET_KIND,
                names=case.names_on_branch,
                is_shape_renamed=case.is_shape_renamed,
            )
            await _copy_inherited_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute=case.attribute)
            if case.is_rebased_before_the_upgrade:
                branch = await rebase_branch(
                    db=db,
                    default_branch=default_branch_scope_class,
                    branch=branch,
                    dependency_provider=dependency_provider_scope_class,
                )
            branches[case.name] = branch
        return branches

    @staticmethod
    async def _read_branches(
        db: InfrahubDatabase, node_ids: dict[str, str], branches: dict[str, Branch]
    ) -> dict[str, dict[str, Any]]:
        """Return, for each case, the open active edges and the read of the renamed attribute of each node."""
        return {
            case.name: {
                name: (
                    await _active_edges(db=db, branch=branches[case.name], node_id=node_id, attribute=case.attribute),
                    await _read(db=db, branch=branches[case.name], node_id=node_id, attribute=case.attribute),
                )
                for name, node_id in node_ids.items()
            }
            for case in RENAMED_ON_BRANCH_CASES
        }

    async def _assert_upgraded(
        self, db: InfrahubDatabase, node_ids: dict[str, str], group_ids: dict[str, str], branches: dict[str, Branch]
    ) -> None:
        own_edges_and_read = (VALUE_AND_FLAG_OF_THE_BRANCH, ("green", True))
        assert await self._read_branches(db=db, node_ids=node_ids, branches=branches) == {
            case.name: {"copied": own_edges_and_read, "control": own_edges_and_read} for case in RENAMED_ON_BRANCH_CASES
        }
        assert await _owners_and_sources(
            db=db, branch=branches[RENAMED_ONCE.name], node_id=node_ids["copied"], attribute="paint"
        ) == {"owners": (group_ids["of-the-branch"],), "sources": (group_ids["of-the-branch"],)}
        assert await _tied_edges(db=db) == []

    async def test_no_edge_is_deleted_before_a_rename(self, db: InfrahubDatabase, node_ids: dict[str, str]) -> None:
        result = await Migration090().execute(migration_input=MigrationInput(db=db))

        assert (result.errors, result.nbr_migrations_executed) == ([], 0)
        assert await _renamed_attributes(db=db) == RenamedAttributes(node_labels=(), name_groups=())

    async def test_the_search_covers_the_kinds_and_the_names_of_the_renamed_attributes(
        self, db: InfrahubDatabase, branches: dict[str, Branch]
    ) -> None:
        """A profile or a template of any kind can hold the attribute, so the search covers all of them."""
        assert await _renamed_attributes(db=db) == RenamedAttributes(
            node_labels=(
                InfrahubKind.OBJECTCOMPONENTTEMPLATE,
                InfrahubKind.OBJECTTEMPLATE,
                InfrahubKind.PROFILE,
                WIDGET_KIND,
            ),
            name_groups=(("color", "paint", "tint"), ("outline", "shape")),
        )

    async def test_a_renamed_attribute_holds_the_inherited_edges_before_the_upgrade(
        self, db: InfrahubDatabase, node_ids: dict[str, str], group_ids: dict[str, str], branches: dict[str, Branch]
    ) -> None:
        assert {
            case.name: await _active_edges(
                db=db, branch=branches[case.name], node_id=node_ids["copied"], attribute=case.attribute
            )
            for case in RENAMED_ON_BRANCH_CASES
        } == {case.name: BOTH_VALUES_AND_FLAGS for case in RENAMED_ON_BRANCH_CASES}
        both = tuple(sorted((group_ids["inherited"], group_ids["of-the-branch"])))
        assert await _owners_and_sources(
            db=db, branch=branches[RENAMED_ONCE.name], node_id=node_ids["copied"], attribute="paint"
        ) == {"owners": both, "sources": both}

    async def test_the_upgrade_deletes_the_inherited_edges_of_each_branch(
        self, db: InfrahubDatabase, node_ids: dict[str, str], group_ids: dict[str, str], branches: dict[str, Branch]
    ) -> None:
        result = await _upgrade(db=db)

        # The value and the flag of `copied` on each branch, then its owner and its source on one branch.
        assert (result.errors, result.nbr_migrations_executed) == ([], 2 * len(RENAMED_ON_BRANCH_CASES) + 2)
        await self._assert_upgraded(db=db, node_ids=node_ids, group_ids=group_ids, branches=branches)
        await verify_graph(db=db, kinds=[WIDGET_KIND])

    async def test_a_second_run_deletes_nothing(
        self, db: InfrahubDatabase, node_ids: dict[str, str], group_ids: dict[str, str], branches: dict[str, Branch]
    ) -> None:
        result = await _upgrade(db=db)

        assert (result.errors, result.nbr_migrations_executed) == ([], 0)
        await self._assert_upgraded(db=db, node_ids=node_ids, group_ids=group_ids, branches=branches)

    async def test_a_rebase_after_the_upgrade_keeps_the_value_and_the_flag_of_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dependency_provider: Provider,
        node_ids: dict[str, str],
        branches: dict[str, Branch],
    ) -> None:
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=branches[REBASED_AFTER_THE_UPGRADE.name],
            dependency_provider=dependency_provider,
        )

        assert {
            name: (
                await _active_edges(db=db, branch=branch, node_id=node_id, attribute="paint"),
                await _read(db=db, branch=branch, node_id=node_id, attribute="paint"),
            )
            for name, node_id in node_ids.items()
        } == {
            "copied": (VALUE_AND_FLAG_OF_THE_BRANCH, ("green", True)),
            "control": (VALUE_AND_FLAG_OF_THE_BRANCH, ("green", True)),
        }


class TestRenamedAttributesOfMergedBranches:
    """Branches that renamed `color` and were merged before the upgrade.

    The methods run in order: the state before the upgrade, the upgrade, then a second run.
    """

    @pytest.fixture(scope="class")
    async def merged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedBranches:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        widget_ids = await _add_nodes(
            db=db, default_branch=default_branch, kind=WIDGET_KIND, names=("copied", "control", "converged")
        )
        gadget_id = (await _add_nodes(db=db, default_branch=default_branch, kind=GADGET_KIND, names=("copied",)))[
            "copied"
        ]
        gizmo_id = (await _add_nodes(db=db, default_branch=default_branch, kind=GIZMO_KIND, names=("copied",)))[
            "copied"
        ]
        group_ids = await create_groups(db=db, names=("inherited", "of-the-branch"))
        await _add_owner_and_source(
            db=db,
            branch=default_branch,
            node_id=widget_ids["copied"],
            attribute="color",
            peer_id=group_ids["inherited"],
        )
        await _rename_color(db=db, branch=default_branch, kind=GIZMO_KIND, names=("paint",))
        await _set_value(
            db=db, branch=default_branch, node_ids=[gizmo_id], attribute="paint", value="green", is_protected=False
        )
        sprocket_id = await _add_sprocket_with_renamed_color(db=db, default_branch=default_branch)
        await _copy_inherited_edges(db=db, branch=default_branch, node_id=sprocket_id, attribute="paint", flags=())

        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        await _set_value(
            db=db,
            branch=branch,
            node_ids=[*widget_ids.values(), gadget_id],
            attribute="color",
            value="green",
            is_protected=True,
        )
        await _set_value(db=db, branch=branch, node_ids=[gizmo_id], attribute="paint", value="red", is_protected=True)
        await _add_owner_and_source(
            db=db, branch=branch, node_id=widget_ids["copied"], attribute="color", peer_id=group_ids["of-the-branch"]
        )
        await _rename_color(db=db, branch=branch, kind=WIDGET_KIND, names=("paint",))
        await _rename_color(db=db, branch=branch, kind=GADGET_KIND, names=("paint",))
        await _rename_color(db=db, branch=branch, kind=GIZMO_KIND, names=("tint",), from_name="paint")
        for name in ("copied", "converged"):
            await _copy_inherited_edges(db=db, branch=branch, node_id=widget_ids[name], attribute="paint")
        await _copy_inherited_edges(db=db, branch=branch, node_id=gadget_id, attribute="paint", flags=())
        await _copy_inherited_edges(db=db, branch=branch, node_id=gizmo_id, attribute="tint", values=("green",))
        await db.execute_query(
            query=ADD_ENDED_DEFAULT_BRANCH_VALUE,
            params={
                "node_id": widget_ids["converged"],
                "attribute": "color",
                "branch": default_branch.name,
                "value": "green",
            },
        )
        await merge_branch(
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=TEST_ACTOR_ID,
        )

        later_branch = await create_branch(branch_name=LATER_BRANCH_NAME, db=db)
        await _set_value(
            db=db, branch=later_branch, node_ids=[gadget_id], attribute="paint", value="blue", is_protected=True
        )
        await _rename_color(db=db, branch=later_branch, kind=GADGET_KIND, names=("tint",), from_name="paint")
        await _copy_inherited_edges(
            db=db, branch=later_branch, node_id=gadget_id, attribute="tint", values=("green", "red"), flags=()
        )
        await merge_branch(
            db=db,
            branch=later_branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=TEST_ACTOR_ID,
        )
        return MergedBranches(
            default_branch=default_branch,
            branch=branch,
            later_branch=later_branch,
            widget_ids=widget_ids,
            gadget_id=gadget_id,
            gizmo_id=gizmo_id,
            sprocket_id=sprocket_id,
            group_ids=group_ids,
        )

    @staticmethod
    async def _assert_upgraded(db: InfrahubDatabase, merged: MergedBranches) -> None:
        default_branch = merged.default_branch
        both_values = {VALUE: ["green", "red"], FLAG: [True]}
        assert {
            name: await _active_edges(db=db, branch=default_branch, node_id=node_id, attribute="paint")
            for name, node_id in merged.widget_ids.items()
        } == {
            "copied": VALUE_AND_FLAG_OF_THE_BRANCH,
            "control": VALUE_AND_FLAG_OF_THE_BRANCH,
            "converged": both_values,
        }
        # The later branch reads the default branch at the time of its start, which is before the upgrade.
        assert {
            (reader.name, name): await _read(db=db, branch=reader, node_id=merged.widget_ids[name], attribute="paint")
            for reader in (default_branch, merged.later_branch)
            for name in ("copied", "control")
        } == {
            (reader.name, name): ("green", True)
            for reader in (default_branch, merged.later_branch)
            for name in ("copied", "control")
        }
        assert await _owners_and_sources(
            db=db, branch=default_branch, node_id=merged.widget_ids["copied"], attribute="paint"
        ) == {"owners": (merged.group_ids["of-the-branch"],), "sources": (merged.group_ids["of-the-branch"],)}
        assert {
            reader.name: (
                await _active_edges(db=db, branch=reader, node_id=merged.gadget_id, attribute="tint"),
                await _read(db=db, branch=reader, node_id=merged.gadget_id, attribute="tint"),
            )
            for reader in (default_branch, merged.later_branch)
        } == {
            reader.name: ({VALUE: ["blue"], FLAG: [True]}, ("blue", True))
            for reader in (default_branch, merged.later_branch)
        }
        assert {
            reader.name: await _active_edges(db=db, branch=reader, node_id=merged.gizmo_id, attribute="tint")
            for reader in (default_branch, merged.branch)
        } == {default_branch.name: both_values, merged.branch.name: {VALUE: ["red"], FLAG: [True]}}
        assert await _active_edges(db=db, branch=default_branch, node_id=merged.sprocket_id, attribute="paint") == {
            VALUE: ["green", "red"],
            FLAG: [False],
        }
        assert await _tied_edges(db=db) == [
            TiedAttributeEdges(
                branch=default_branch.name, node_kind=kind, attribute_name=attribute, edge_type=VALUE, nb_attributes=1
            )
            for kind, attribute in ((GIZMO_KIND, "tint"), (SPROCKET_KIND, "paint"), (WIDGET_KIND, "paint"))
        ]

    async def test_the_default_branch_holds_the_inherited_edges_before_the_upgrade(
        self, db: InfrahubDatabase, merged: MergedBranches
    ) -> None:
        default_branch = merged.default_branch
        three_values = {VALUE: ["blue", "green", "red"], FLAG: [True]}
        both_owners = tuple(sorted(merged.group_ids.values()))
        assert await _active_edges(
            db=db, branch=default_branch, node_id=merged.widget_ids["copied"], attribute="paint"
        ) == (BOTH_VALUES_AND_FLAGS)
        assert await _owners_and_sources(
            db=db, branch=default_branch, node_id=merged.widget_ids["copied"], attribute="paint"
        ) == {"owners": both_owners, "sources": both_owners}
        assert {
            reader.name: await _active_edges(db=db, branch=reader, node_id=merged.gadget_id, attribute="tint")
            for reader in (default_branch, merged.later_branch)
        } == {default_branch.name: three_values, merged.later_branch.name: three_values}
        assert await _active_edges(db=db, branch=default_branch, node_id=merged.gizmo_id, attribute="tint") == (
            BOTH_VALUES_AND_FLAGS
        )

    async def test_the_upgrade_deletes_the_inherited_edges_of_each_branch(
        self, db: InfrahubDatabase, merged: MergedBranches
    ) -> None:
        result = await _upgrade(db=db)

        # Widget: 6 edges of the branch (the value and the flag of two nodes, an owner and a source), then 5 of the
        # default branch, where the value of `converged` stays.
        # Gadget: 1 value of `paint` on the branch, then 2 values of `tint` on the later branch and on the default
        # branch.
        # Gizmo: the value and the flag of the branch, then the flag of the default branch.
        # Sprocket: no edge, because the vertex of `color` held both values.
        assert (result.errors, result.nbr_migrations_executed) == ([], 11 + 5 + 3)
        await self._assert_upgraded(db=db, merged=merged)
        await verify_graph(db=db, kinds=[WIDGET_KIND, GADGET_KIND, GIZMO_KIND])

    async def test_a_second_run_deletes_nothing(self, db: InfrahubDatabase, merged: MergedBranches) -> None:
        result = await _upgrade(db=db)

        assert (result.errors, result.nbr_migrations_executed) == ([], 0)
        await self._assert_upgraded(db=db, merged=merged)
