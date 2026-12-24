"""What a branch reads for the attributes whose kind or name it changed, on a node that the default branch created."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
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

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

WIDGET_KIND = "TestingWidget"
BRANCH_NAME = "changed-attributes"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
SHAPE: dict[str, Any] = {"name": "shape", "kind": "Text", "optional": True}
NOTES: dict[str, Any] = {"name": "notes", "kind": "Text", "optional": True}
NOTES_AS_TEXT_AREA: dict[str, Any] = {**NOTES, "kind": "TextArea"}

ACTIVE_BRANCH_EDGES = """
MATCH (:Node {uuid: $node_id})-[:HAS_ATTRIBUTE]->(:Attribute {name: $attribute})-[edge {branch: $branch}]->(peer)
WHERE type(edge) IN $edge_types AND edge.status = "active" AND edge.to IS NULL
RETURN type(edge) AS edge_type, collect(peer.value) AS values
"""


@dataclass(frozen=True)
class AttributeOnBranch:
    value: str
    """The value that the node manager and a GraphQL query return."""

    is_protected: bool = False
    owners: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class Widget:
    node_id: str
    paint: AttributeOnBranch
    """The attribute `color`, of which the branch changed every property before it renamed it to `paint`."""


async def _read(db: InfrahubDatabase, branch: Branch, node_id: str, attribute: str) -> AttributeOnBranch:
    """Return the attribute as the branch reads it, after checking that each read and each active edge give one value."""
    node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
    read = node.get_attribute(attribute)
    result = await graphql_query(
        query="query($ids: [ID]) { TestingWidget(ids: $ids) { edges { node { %s { value } } } } }" % attribute,
        db=db,
        branch=branch,
        variables={"ids": [node_id]},
    )
    assert result.errors is None, result.errors
    assert result.data is not None
    [edge] = result.data[WIDGET_KIND]["edges"]
    assert edge["node"][attribute]["value"] == read.value

    rows = await db.execute_query(
        query=ACTIVE_BRANCH_EDGES,
        params={
            "node_id": node_id,
            "attribute": attribute,
            "branch": branch.name,
            "edge_types": [DatabaseEdgeType.HAS_VALUE.value, DatabaseEdgeType.IS_PROTECTED.value],
        },
    )
    active_values = {row["edge_type"]: row["values"] for row in rows}
    assert active_values[DatabaseEdgeType.HAS_VALUE.value] == [read.value]
    # A branch that changed neither the flag nor the name of the attribute has no edge of its own for the flag.
    assert active_values.get(DatabaseEdgeType.IS_PROTECTED.value, [read.is_protected]) == [read.is_protected]

    holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute=attribute)
    return AttributeOnBranch(
        value=read.value,
        is_protected=read.is_protected,
        owners=await read_owners(db=db, branch=branch, node_id=node_id, holder=holder) or (),
        sources=await read_owners(db=db, branch=branch, node_id=node_id, holder=holder.sources()) or (),
    )


class TestAttributesThatTheBranchChanged:
    """One node goes through a schema change of the branch, a rebase, then a second schema change of the branch."""

    @pytest.fixture(scope="class")
    async def widget(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Widget:
        """The node after the branch changed its data, renamed `color` to `paint` and made `notes` a TextArea."""
        main = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=main)
        await load_schema_file(db=db, branch=main, schema_file=widget_file([NAME, COLOR, SHAPE, NOTES]))
        groups = await create_groups(
            db=db, names=("inherited-owner", "inherited-source", "owner-a", "owner-b", "source-a", "source-b")
        )
        color = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute="color")
        node = await add_node(db=db, kind=WIDGET_KIND, name="widget", color="red", shape="square", notes="spare")
        for holder, group in ((color, "inherited-owner"), (color.sources(), "inherited-source")):
            await set_owners(db=db, branch=main, node_id=node.id, owner_ids=(groups[group],), holder=holder)

        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        on_branch = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
        on_branch.get_attribute("color").value = "green"
        on_branch.get_attribute("color").is_protected = True
        on_branch.get_attribute("shape").value = "round"
        await on_branch.save(db=db)
        paint = AttributeOnBranch(
            value="green",
            is_protected=True,
            owners=tuple(sorted((groups["owner-a"], groups["owner-b"]))),
            sources=tuple(sorted((groups["source-a"], groups["source-b"]))),
        )
        for holder, group_ids in ((color, paint.owners), (color.sources(), paint.sources)):
            await set_owners(db=db, branch=branch, node_id=node.id, owner_ids=group_ids, holder=holder)

        renamed_color = renamed_attribute(branch=branch, kind=WIDGET_KIND, attribute=COLOR, new_name="paint")
        await load_schema_file(
            db=db, branch=branch, schema_file=widget_file([NAME, renamed_color, SHAPE, NOTES_AS_TEXT_AREA])
        )
        return Widget(node_id=node.id, paint=paint)

    async def test_a_schema_change_keeps_what_the_branch_read_before_it(
        self, db: InfrahubDatabase, widget: Widget
    ) -> None:
        branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)

        assert {name: await _read(db, branch, widget.node_id, name) for name in ("paint", "notes")} == {
            "paint": widget.paint,
            "notes": AttributeOnBranch(value="spare"),
        }

    async def test_a_rebase_keeps_what_the_branch_read_before_it(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, dependency_provider: Provider, widget: Widget
    ) -> None:
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=await Branch.get_by_name(db=db, name=BRANCH_NAME),
            dependency_provider=dependency_provider,
        )

        assert {name: await _read(db, branch, widget.node_id, name) for name in ("paint", "shape", "notes")} == {
            "paint": widget.paint,
            "shape": AttributeOnBranch(value="round"),
            "notes": AttributeOnBranch(value="spare"),
        }

    async def test_a_rename_after_the_rebase_keeps_what_the_branch_read_before_it(
        self, db: InfrahubDatabase, widget: Widget
    ) -> None:
        """Every edge of the branch starts at the time of the rebase, so their start times do not order them."""
        branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        outline, remarks = (
            renamed_attribute(branch=branch, kind=WIDGET_KIND, attribute=attribute, new_name=new_name)
            for attribute, new_name in ((SHAPE, "outline"), (NOTES_AS_TEXT_AREA, "remarks"))
        )

        await load_schema_file(
            db=db, branch=branch, schema_file=widget_file([NAME, {**COLOR, "name": "paint"}, outline, remarks])
        )

        assert {name: await _read(db, branch, widget.node_id, name) for name in ("paint", "outline", "remarks")} == {
            "paint": widget.paint,
            "outline": AttributeOnBranch(value="round"),
            "remarks": AttributeOnBranch(value="spare"),
        }
        await verify_graph(db=db)
