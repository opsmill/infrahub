"""What a branch reads for an attribute whose kind or name it changed, on a node that the default branch created.

Each test uses a node and a branch of its own, after the same schema of the default branch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import HolderKey, HolderVertex
from infrahub.database.validation import verify_graph
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.graphql import graphql_query
from tests.helpers.ownership import add_node, create_groups, read_owners, set_owners
from tests.helpers.schema_load import renamed_attribute, store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}

OPEN_BRANCH_EDGES = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(:Attribute {name: $attribute})-[edge {branch: $branch}]->(peer)
WHERE type(edge) = $edge_type AND edge.to IS NULL
RETURN edge.status AS status, peer.value AS value, edge.from AS start_time
ORDER BY status, value
"""


@dataclass(frozen=True)
class BranchEdge:
    status: str
    value: Any
    start_time: str


@dataclass(frozen=True)
class ValueReads:
    node_manager: Any
    graphql: Any


async def _read_value(db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str) -> ValueReads:
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    result = await graphql_query(
        query="query($ids: [ID]) { TestingWidget(ids: $ids) { edges { node { %s { value } } } } }" % attribute,
        db=db,
        branch=branch,
        variables={"ids": [node_id]},
    )
    assert result.errors is None, result.errors
    assert result.data is not None
    [edge] = result.data[WIDGET_KIND]["edges"]
    return ValueReads(node_manager=node.get_attribute(attribute).value, graphql=edge["node"][attribute]["value"])


async def _open_branch_edges(
    db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str, edge_type: DatabaseEdgeType
) -> list[BranchEdge]:
    """Return the open edges that the branch itself holds on the attribute, sorted by status then by value."""
    rows = await db.execute_query(
        query=OPEN_BRANCH_EDGES,
        params={"node_id": node_id, "attribute": attribute, "branch": branch.name, "edge_type": edge_type.value},
    )
    return [BranchEdge(status=row["status"], value=row["value"], start_time=row["start_time"]) for row in rows]


async def _assert_value(db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str, value: str) -> None:
    """Check that the branch holds one value edge on the attribute, active, and that each read returns its value."""
    edges = await _open_branch_edges(
        db=db, branch=branch, node_id=node_id, attribute=attribute, edge_type=DatabaseEdgeType.HAS_VALUE
    )
    assert [(edge.status, edge.value) for edge in edges] == [("active", value)]
    assert await _read_value(db=db, branch=branch, node_id=node_id, attribute=attribute) == ValueReads(
        node_manager=value, graphql=value
    )


async def _set_color(db: InfrahubDatabase, branch: Branch, node_id: str, value: str) -> None:
    widget = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    widget.get_attribute("color").value = value
    await widget.save(db=db)


async def _change_color_to_text_area(db: InfrahubDatabase, branch: Branch) -> None:
    await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, {**COLOR, "kind": "TextArea"}]))


async def _rename_color_to_paint(db: InfrahubDatabase, branch: Branch, kind: str = "Text") -> None:
    paint = renamed_attribute(branch=branch, kind=WIDGET_KIND, attribute={**COLOR, "kind": kind}, new_name="paint")
    await load_schema_file(db=db, branch=branch, schema_file=widget_file([NAME, paint]))


@pytest.fixture(scope="class")
async def widget_branch(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
) -> Branch:
    """The default branch, with its whole schema stored in the database and the widget kind loaded."""
    await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
    await load_schema_file(db=db, branch=default_branch_scope_class, schema_file=widget_file([NAME, COLOR]))
    return default_branch_scope_class


class TestValueAfterAKindChangeOnTheBranch:
    async def test_the_branch_reads_the_value_that_the_node_had_before_the_change(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        widget = await add_node(db=db, kind=WIDGET_KIND, name="kind-changed", color="red")
        branch = await create_branch(branch_name="kind-changed", db=db)
        red = ValueReads(node_manager="red", graphql="red")

        await _change_color_to_text_area(db=db, branch=branch)

        edges = await _open_branch_edges(
            db=db, branch=branch, node_id=widget.id, attribute="color", edge_type=DatabaseEdgeType.HAS_VALUE
        )
        assert [(edge.status, edge.value) for edge in edges] == [("active", "red"), ("deleted", "red")]
        assert edges[0].start_time == edges[1].start_time
        assert await _read_value(db=db, branch=branch, node_id=widget.id, attribute="color") == red

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        assert await _read_value(db=db, branch=branch, node_id=widget.id, attribute="color") == red


class TestPropertiesAfterARenameOnTheBranch:
    async def test_the_renamed_attribute_holds_the_value_that_the_branch_set(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        widget = await add_node(db=db, kind=WIDGET_KIND, name="value-renamed", color="red")
        branch = await create_branch(branch_name="value-renamed", db=db)
        await _set_color(db=db, branch=branch, node_id=widget.id, value="green")

        await _rename_color_to_paint(db=db, branch=branch)

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="green")

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="green")
        await verify_graph(db=db)

    async def test_the_renamed_attribute_holds_the_protected_flag_that_the_branch_set(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        async def assert_paint_is_protected(on_branch: Branch) -> None:
            edges = await _open_branch_edges(
                db=db,
                branch=on_branch,
                node_id=widget.id,
                attribute="paint",
                edge_type=DatabaseEdgeType.IS_PROTECTED,
            )
            assert [(edge.status, edge.value) for edge in edges] == [("active", True)]
            node = await NodeManager.get_one(db=db, id=widget.id, branch=on_branch, raise_on_error=True)
            assert node.get_attribute("paint").is_protected is True

        widget = await add_node(db=db, kind=WIDGET_KIND, name="flag-renamed", color="red")
        branch = await create_branch(branch_name="flag-renamed", db=db)
        on_branch = await NodeManager.get_one(db=db, id=widget.id, branch=branch, raise_on_error=True)
        assert on_branch.get_attribute("color").is_protected is False
        on_branch.get_attribute("color").is_protected = True
        await on_branch.save(db=db)

        await _rename_color_to_paint(db=db, branch=branch)

        await assert_paint_is_protected(on_branch=branch)

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await assert_paint_is_protected(on_branch=branch)

    async def test_the_renamed_attribute_holds_every_owner_and_source_that_the_branch_set(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        groups = await create_groups(
            db=db, names=("inherited-owner", "inherited-source", "owner-a", "owner-b", "source-a", "source-b")
        )
        owner_ids = tuple(sorted((groups["owner-a"], groups["owner-b"])))
        source_ids = tuple(sorted((groups["source-a"], groups["source-b"])))
        color = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="color")
        paint = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="paint")

        async def assert_paint_owners_and_sources(on_branch: Branch) -> None:
            assert await read_owners(db=db, branch=on_branch, node_id=widget.id, holder=paint) == owner_ids
            assert await read_owners(db=db, branch=on_branch, node_id=widget.id, holder=paint.sources()) == source_ids

        widget = await add_node(db=db, kind=WIDGET_KIND, name="owners-renamed", color="red")
        for holder, name in ((color, "inherited-owner"), (color.sources(), "inherited-source")):
            await set_owners(db=db, branch=widget_branch, node_id=widget.id, owner_ids=(groups[name],), holder=holder)
        branch = await create_branch(branch_name="owners-renamed", db=db)
        for holder, new_ids in ((color, owner_ids), (color.sources(), source_ids)):
            await set_owners(db=db, branch=branch, node_id=widget.id, owner_ids=new_ids, holder=holder)

        await _rename_color_to_paint(db=db, branch=branch)

        await assert_paint_owners_and_sources(on_branch=branch)

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await assert_paint_owners_and_sources(on_branch=branch)

    async def test_a_rename_after_the_rebase_keeps_the_value_that_the_branch_set(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        widget = await add_node(db=db, kind=WIDGET_KIND, name="value-rebased", color="red")
        branch = await create_branch(branch_name="value-rebased", db=db)
        await _set_color(db=db, branch=branch, node_id=widget.id, value="green")
        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await _rename_color_to_paint(db=db, branch=branch)

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="green")

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="green")

    async def test_a_rename_after_a_kind_change_and_a_rebase_keeps_the_value(
        self, db: InfrahubDatabase, widget_branch: Branch, dependency_provider: Provider
    ) -> None:
        widget = await add_node(db=db, kind=WIDGET_KIND, name="kind-rebased", color="red")
        branch = await create_branch(branch_name="kind-rebased", db=db)
        await _change_color_to_text_area(db=db, branch=branch)
        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )
        edges = await _open_branch_edges(
            db=db, branch=branch, node_id=widget.id, attribute="color", edge_type=DatabaseEdgeType.HAS_VALUE
        )
        assert [edge.status for edge in edges] == ["active", "deleted"]
        assert edges[0].start_time == edges[1].start_time

        await _rename_color_to_paint(db=db, branch=branch, kind="TextArea")

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="red")

        branch = await rebase_branch(
            db=db, default_branch=widget_branch, branch=branch, dependency_provider=dependency_provider
        )

        await _assert_value(db=db, branch=branch, node_id=widget.id, attribute="paint", value="red")
