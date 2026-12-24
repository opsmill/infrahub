"""The upgrade of attributes to which an earlier release copied the inherited value or protected flag at a rename."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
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
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.agnostic_edges import TEST_ACTOR_ID
from tests.helpers.ownership import add_node, create_groups, read_owners
from tests.helpers.schema_load import renamed_attribute, store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
BRANCH_NAME = "renamed-attributes"
LATER_BRANCH_NAME = "created-after-the-merge"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SHAPE: dict[str, Any] = {"name": "shape", "kind": "Text", "optional": True}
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


class RebaseTime(Enum):
    NEVER = auto()
    BEFORE_THE_UPGRADE = auto()
    AFTER_THE_UPGRADE = auto()


@dataclass(frozen=True)
class RenamedOnBranchCase:
    name: str
    names_on_branch: tuple[str, ...]
    """The names that the branch gave to `color`, in the order of its renames."""

    rebase: RebaseTime = RebaseTime.NEVER


RENAMED_ON_BRANCH_CASES: list[RenamedOnBranchCase] = [
    RenamedOnBranchCase(name="renamed-once", names_on_branch=("paint",)),
    RenamedOnBranchCase(name="renamed-twice", names_on_branch=("paint", "tint")),
    RenamedOnBranchCase(
        name="renamed-once-rebased-before-the-upgrade",
        names_on_branch=("paint",),
        rebase=RebaseTime.BEFORE_THE_UPGRADE,
    ),
    RenamedOnBranchCase(
        name="renamed-once-rebased-after-the-upgrade",
        names_on_branch=("paint",),
        rebase=RebaseTime.AFTER_THE_UPGRADE,
    ),
]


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


async def _load_widgets(db: InfrahubDatabase, default_branch: Branch, names: tuple[str, ...]) -> dict[str, str]:
    """Create widgets with a red color and a green shape on the default branch, and return their IDs by name."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([NAME, COLOR, SHAPE]))
    return {name: (await add_node(db=db, kind=WIDGET_KIND, name=name, color="red", shape="green")).id for name in names}


async def _recolor_on_a_new_branch(db: InfrahubDatabase, node_ids: dict[str, str]) -> Branch:
    """Create a branch that gives every widget a green protected color."""
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    for node_id in node_ids.values():
        on_branch = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
        on_branch.get_attribute("color").value = "green"
        on_branch.get_attribute("color").is_protected = True
        await on_branch.save(db=db)
    return branch


async def _rename_color(
    db: InfrahubDatabase, branch: Branch, names: tuple[str, ...], shape: dict[str, Any], from_name: str = "color"
) -> None:
    """Rename `color` on the branch to each name in turn, with one schema load for each rename.

    `from_name` is the name that an earlier rename gave to `color` on this branch.
    """
    current = {**COLOR, "name": from_name}
    for new_name in names:
        renamed = renamed_attribute(branch=branch, kind=WIDGET_KIND, attribute=current, new_name=new_name)
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, renamed, shape]))
        current = {**COLOR, "name": new_name}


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


async def test_the_search_covers_the_kinds_and_the_names_of_the_renamed_attributes(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """A profile or a template of any kind can hold the attribute, so the search covers all of them."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("widget",))
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    assert await _renamed_attributes(db=db) == RenamedAttributes(node_labels=(), name_groups=())
    result_without_a_rename = await Migration090().execute(migration_input=MigrationInput(db=db))

    await _rename_color(db=db, branch=branch, names=("paint", "tint"), shape=SHAPE)

    assert (result_without_a_rename.errors, result_without_a_rename.nbr_migrations_executed) == ([], 0)
    assert await _renamed_attributes(db=db) == RenamedAttributes(
        node_labels=(
            InfrahubKind.OBJECTCOMPONENTTEMPLATE,
            InfrahubKind.OBJECTTEMPLATE,
            InfrahubKind.PROFILE,
            WIDGET_KIND,
        ),
        name_groups=(("color", "paint", "tint"),),
    )


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in RENAMED_ON_BRANCH_CASES])
async def test_a_branch_reads_its_own_value_and_flag_after_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    case: RenamedOnBranchCase,
) -> None:
    """The attribute of `copied` also holds the inherited value and flag; `control` holds what the rename writes now."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied", "control"))
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _rename_color(db=db, branch=branch, names=case.names_on_branch, shape=SHAPE)
    attribute = case.names_on_branch[-1]
    await _copy_inherited_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute=attribute)
    if case.rebase is RebaseTime.BEFORE_THE_UPGRADE:
        branch = await rebase_branch(
            db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
        )
    assert await _active_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute=attribute) == (
        BOTH_VALUES_AND_FLAGS
    )

    result = await Migration090().execute(migration_input=MigrationInput(db=db))
    second_result = await Migration090().execute(migration_input=MigrationInput(db=db))
    if case.rebase is RebaseTime.AFTER_THE_UPGRADE:
        branch = await rebase_branch(
            db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider
        )

    assert (result.errors, result.nbr_migrations_executed) == ([], 2)
    assert (second_result.errors, second_result.nbr_migrations_executed) == ([], 0)
    assert {
        name: await _active_edges(db=db, branch=branch, node_id=node_id, attribute=attribute)
        for name, node_id in node_ids.items()
    } == {"copied": VALUE_AND_FLAG_OF_THE_BRANCH, "control": VALUE_AND_FLAG_OF_THE_BRANCH}
    assert {
        name: await _read(db=db, branch=branch, node_id=node_id, attribute=attribute)
        for name, node_id in node_ids.items()
    } == {"copied": ("green", True), "control": ("green", True)}
    assert await _tied_edges(db=db) == []


async def test_a_branch_reads_its_own_value_when_another_renamed_attribute_hides_that_value(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """The branch also renamed `shape`, whose inherited value is the value that the branch gave to `color`."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied",))
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    outline = renamed_attribute(branch=branch, kind=WIDGET_KIND, attribute=SHAPE, new_name="outline")
    await _rename_color(db=db, branch=branch, names=("paint",), shape=outline)
    await _copy_inherited_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute="paint")

    result = await Migration090().execute(migration_input=MigrationInput(db=db))

    assert (result.errors, result.nbr_migrations_executed) == ([], 2)
    assert await _active_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute="paint") == (
        VALUE_AND_FLAG_OF_THE_BRANCH
    )
    assert await _tied_edges(db=db) == []


async def test_the_default_branch_reads_the_value_and_flag_of_a_merged_branch_after_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The default branch held the value of the branch on `converged` at an earlier time, so its two values stay."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied", "control", "converged"))
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _rename_color(db=db, branch=branch, names=("paint",), shape=SHAPE)
    for name in ("copied", "converged"):
        await _copy_inherited_edges(db=db, branch=branch, node_id=node_ids[name], attribute="paint")
    await db.execute_query(
        query=ADD_ENDED_DEFAULT_BRANCH_VALUE,
        params={
            "node_id": node_ids["converged"],
            "attribute": "color",
            "branch": default_branch.name,
            "value": "green",
        },
    )
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    assert await _active_edges(db=db, branch=default_branch, node_id=node_ids["copied"], attribute="paint") == (
        BOTH_VALUES_AND_FLAGS
    )

    result = await Migration090().execute(migration_input=MigrationInput(db=db))
    second_result = await Migration090().execute(migration_input=MigrationInput(db=db))

    # Every copied edge of the merged branch, and on the default branch every one but the value of `converged`.
    assert (result.errors, result.nbr_migrations_executed) == ([], 7)
    assert (second_result.errors, second_result.nbr_migrations_executed) == ([], 0)
    assert {
        name: await _active_edges(db=db, branch=default_branch, node_id=node_id, attribute="paint")
        for name, node_id in node_ids.items()
    } == {
        "copied": VALUE_AND_FLAG_OF_THE_BRANCH,
        "control": VALUE_AND_FLAG_OF_THE_BRANCH,
        "converged": {VALUE: ["green", "red"], FLAG: [True]},
    }
    assert {
        name: await _read(db=db, branch=default_branch, node_id=node_ids[name], attribute="paint")
        for name in ("copied", "control")
    } == {"copied": ("green", True), "control": ("green", True)}
    assert await _tied_edges(db=db) == [
        TiedAttributeEdges(
            branch=default_branch.name,
            node_kind=WIDGET_KIND,
            attribute_name="paint",
            edge_type=VALUE,
            nb_attributes=1,
        )
    ]


async def test_the_default_branch_keeps_two_values_that_it_both_held_under_the_previous_name(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The default branch renamed `color` to `paint` and set green, then a branch set red again and renamed `paint`.

    The vertex of `paint` held both values on the default branch, so its edges do not tell which value the merge
    kept.
    """
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied",))
    node_id = node_ids["copied"]
    await _rename_color(db=db, branch=default_branch, names=("paint",), shape=SHAPE)
    on_default_branch = await NodeManager.get_one(db=db, id=node_id, branch=default_branch, raise_on_error=True)
    on_default_branch.get_attribute("paint").value = "green"
    await on_default_branch.save(db=db)
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    on_branch = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    on_branch.get_attribute("paint").value = "red"
    on_branch.get_attribute("paint").is_protected = True
    await on_branch.save(db=db)
    await _rename_color(db=db, branch=branch, names=("tint",), shape=SHAPE, from_name="paint")
    await _copy_inherited_edges(db=db, branch=branch, node_id=node_id, attribute="tint", values=("green",))
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    assert await _active_edges(db=db, branch=default_branch, node_id=node_id, attribute="tint") == (
        BOTH_VALUES_AND_FLAGS
    )

    result = await Migration090().execute(migration_input=MigrationInput(db=db))

    # The copied value and flag of the merged branch, then the flag of the default branch.
    assert (result.errors, result.nbr_migrations_executed) == ([], 3)
    assert await _active_edges(db=db, branch=branch, node_id=node_id, attribute="tint") == {
        VALUE: ["red"],
        FLAG: [True],
    }
    assert await _active_edges(db=db, branch=default_branch, node_id=node_id, attribute="tint") == {
        VALUE: ["green", "red"],
        FLAG: [True],
    }
    assert await _tied_edges(db=db) == [
        TiedAttributeEdges(
            branch=default_branch.name, node_kind=WIDGET_KIND, attribute_name="tint", edge_type=VALUE, nb_attributes=1
        )
    ]


async def test_a_branch_created_after_the_merge_reads_the_value_and_flag_of_the_merged_branch_after_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The later branch reads the default branch at the time of its start, which is before the upgrade."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied", "control"))
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _rename_color(db=db, branch=branch, names=("paint",), shape=SHAPE)
    await _copy_inherited_edges(db=db, branch=branch, node_id=node_ids["copied"], attribute="paint")
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    later_branch = await create_branch(branch_name=LATER_BRANCH_NAME, db=db)
    assert await _active_edges(db=db, branch=default_branch, node_id=node_ids["copied"], attribute="paint") == (
        BOTH_VALUES_AND_FLAGS
    )

    result = await Migration090().execute(migration_input=MigrationInput(db=db))

    assert result.errors == []
    assert {
        name: await _read(db=db, branch=later_branch, node_id=node_id, attribute="paint")
        for name, node_id in node_ids.items()
    } == {"copied": ("green", True), "control": ("green", True)}
    assert await _tied_edges(db=db) == []


async def test_the_default_branch_reads_the_value_of_a_later_branch_that_renamed_the_attribute_again(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    """The default branch holds two values when the later branch starts, so the second rename copied both."""
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied",))
    node_id = node_ids["copied"]
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _rename_color(db=db, branch=branch, names=("paint",), shape=SHAPE)
    await _copy_inherited_edges(db=db, branch=branch, node_id=node_id, attribute="paint", flags=())
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    later_branch = await create_branch(branch_name=LATER_BRANCH_NAME, db=db)
    on_later_branch = await NodeManager.get_one(db=db, id=node_id, branch=later_branch, raise_on_error=True)
    on_later_branch.get_attribute("paint").value = "blue"
    await on_later_branch.save(db=db)
    await _rename_color(db=db, branch=later_branch, names=("tint",), shape=SHAPE, from_name="paint")
    await _copy_inherited_edges(
        db=db, branch=later_branch, node_id=node_id, attribute="tint", values=("green", "red"), flags=()
    )
    await merge_branch(
        db=db,
        branch=later_branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    three_values = {VALUE: ["blue", "green", "red"], FLAG: [True]}
    assert {
        name: await _active_edges(db=db, branch=tied_branch, node_id=node_id, attribute="tint")
        for name, tied_branch in (("later", later_branch), ("default", default_branch))
    } == {"later": three_values, "default": three_values}

    result = await Migration090().execute(migration_input=MigrationInput(db=db))

    # One value of `paint` on the first branch, then two values of `tint` on the later branch and on the default branch.
    assert (result.errors, result.nbr_migrations_executed) == ([], 5)
    assert {
        name: await _active_edges(db=db, branch=tied_branch, node_id=node_id, attribute="tint")
        for name, tied_branch in (("later", later_branch), ("default", default_branch))
    } == {"later": {VALUE: ["blue"], FLAG: [True]}, "default": {VALUE: ["blue"], FLAG: [True]}}
    assert await _read(db=db, branch=default_branch, node_id=node_id, attribute="tint") == ("blue", True)
    assert await _tied_edges(db=db) == []


async def test_a_branch_reads_its_own_owner_and_source_after_the_upgrade(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    """The branch replaced the owner and the source of `color` before the rename, and the rename copied both.

    It also replaced those of `shape`, which is not renamed and whose inherited owner is the one it gave to `color`.
    """
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied",))
    node_id = node_ids["copied"]
    groups = await create_groups(db=db, names=("inherited", "of-the-branch", "other"))
    await _add_owner_and_source(
        db=db, branch=default_branch, node_id=node_id, attribute="color", peer_id=groups["inherited"]
    )
    await _add_owner_and_source(
        db=db, branch=default_branch, node_id=node_id, attribute="shape", peer_id=groups["of-the-branch"]
    )
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _add_owner_and_source(
        db=db, branch=branch, node_id=node_id, attribute="color", peer_id=groups["of-the-branch"]
    )
    await _add_owner_and_source(db=db, branch=branch, node_id=node_id, attribute="shape", peer_id=groups["other"])
    await _rename_color(db=db, branch=branch, names=("paint",), shape=SHAPE)
    both = tuple(sorted((groups["inherited"], groups["of-the-branch"])))
    assert await _owners_and_sources(db=db, branch=branch, node_id=node_id, attribute="paint") == {
        "owners": both,
        "sources": both,
    }

    await Migration087().execute(migration_input=MigrationInput(db=db))
    result = await Migration090().execute(migration_input=MigrationInput(db=db))
    second_result = await Migration090().execute(migration_input=MigrationInput(db=db))

    assert (result.errors, result.nbr_migrations_executed) == ([], 2)
    assert (second_result.errors, second_result.nbr_migrations_executed) == ([], 0)
    assert await _owners_and_sources(db=db, branch=branch, node_id=node_id, attribute="paint") == {
        "owners": (groups["of-the-branch"],),
        "sources": (groups["of-the-branch"],),
    }
    assert await _read(db=db, branch=branch, node_id=node_id, attribute="paint") == ("green", True)
    assert await _tied_edges(db=db) == []


async def test_the_default_branch_reads_the_owner_and_source_of_a_merged_branch_after_the_upgrade(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    node_ids = await _load_widgets(db=db, default_branch=default_branch, names=("copied",))
    node_id = node_ids["copied"]
    groups = await create_groups(db=db, names=("inherited", "of-the-branch"))
    await _add_owner_and_source(
        db=db, branch=default_branch, node_id=node_id, attribute="color", peer_id=groups["inherited"]
    )
    branch = await _recolor_on_a_new_branch(db=db, node_ids=node_ids)
    await _add_owner_and_source(
        db=db, branch=branch, node_id=node_id, attribute="color", peer_id=groups["of-the-branch"]
    )
    await _rename_color(db=db, branch=branch, names=("paint",), shape=SHAPE)
    await merge_branch(
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=TEST_ACTOR_ID,
    )
    both = tuple(sorted((groups["inherited"], groups["of-the-branch"])))
    assert await _owners_and_sources(db=db, branch=default_branch, node_id=node_id, attribute="paint") == {
        "owners": both,
        "sources": both,
    }

    await Migration087().execute(migration_input=MigrationInput(db=db))
    result = await Migration090().execute(migration_input=MigrationInput(db=db))

    # The owner and the source of `paint` on the merged branch, then on the default branch.
    assert (result.errors, result.nbr_migrations_executed) == ([], 4)
    assert await _owners_and_sources(db=db, branch=default_branch, node_id=node_id, attribute="paint") == {
        "owners": (groups["of-the-branch"],),
        "sources": (groups["of-the-branch"],),
    }
    assert await _tied_edges(db=db) == []
