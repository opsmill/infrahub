"""The rebase of a branch after the default branch renamed an attribute, a relationship and a kind."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeStepDirection
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_repository
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import rebase_branch
from tests.helpers.branch_edges import read_edges
from tests.helpers.schema_load import (
    attribute_id,
    kind_definition,
    load_schema_on_branch,
    renamed_attribute,
    schema_file,
)
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

TAG_KIND = "TestingTag"
WIDGET_KIND = "TestingWidget"
RACK_KIND = "TestingRack"
CABINET_KIND = "TestingCabinet"
NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
MODEL: dict[str, Any] = {"name": "model", "kind": "Text", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True}
TAGS: dict[str, Any] = {"name": "tags", "peer": TAG_KIND, "cardinality": "many", "optional": True}
MODEL_LABEL = "Model number"
SCHEMA_LABELS = frozenset(INTERNAL_SCHEMA_NODE_KINDS)


async def _load(db: InfrahubDatabase, branch: Branch, *nodes: dict[str, Any]) -> None:
    await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes)))


def _widget(*attributes: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return kind_definition("Widget", attributes=attributes, **properties)


async def _read_start_times_of_schema_edges(db: InfrahubDatabase, branch: Branch, default_branch: Branch) -> set[str]:
    """Return the start time of each edge that the branch holds for the kinds of its schema and for their fields."""
    branch_edges = list((await read_edges(db=db, branch_name=branch.name)).values())
    default_branch_edges = (await read_edges(db=db, branch_name=default_branch.name)).values()
    schema_ids = {
        edge.start.properties["uuid"]
        for edge in (*branch_edges, *default_branch_edges)
        if edge.start.labels & SCHEMA_LABELS
    }
    field_ids = {
        edge.end.properties["uuid"]
        for edge in (*branch_edges, *default_branch_edges)
        if edge.edge_type in {"HAS_ATTRIBUTE", "IS_RELATED"} and edge.start.properties["uuid"] in schema_ids
    }
    return {
        edge.properties["from"] for edge in branch_edges if edge.start.properties.get("uuid") in schema_ids | field_ids
    }


@dataclass(frozen=True)
class RenamesOnTheDefaultBranch:
    """The branches created before the default branch renamed `model`, `tags` and the rack kind, and the nodes from before."""

    unchanged_branch: Branch
    hfid_branch: Branch
    """The branch that added `size`, then a human-friendly ID that names `model`."""

    label_branch: Branch
    """The branch that changed the label of `model`."""

    tag_id: str
    widget_id: str
    rack_id: str
    widget_of_hfid_branch_id: str
    size_id: str
    """The ID of the attribute `size` on the branch that added it."""


class TestRebaseAfterRenamesOnTheDefaultBranch:
    @pytest.fixture(scope="class")
    async def renames(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> RenamesOnTheDefaultBranch:
        default_branch = default_branch_scope_class
        await _load(
            db,
            default_branch,
            kind_definition("Tag", attributes=[NAME]),
            _widget(NAME, MODEL, relationships=[TAGS]),
            kind_definition("Rack", attributes=[NAME]),
        )
        tag = await create_and_save(db=db, branch=default_branch, schema=TAG_KIND, name="blue")
        widget = await create_and_save(
            db=db, branch=default_branch, schema=WIDGET_KIND, name="cog", model="X1", tags=[tag.id]
        )
        rack = await create_and_save(db=db, branch=default_branch, schema=RACK_KIND, name="rack-1")

        unchanged_branch = await create_branch(db=db, branch_name="unchanged")
        hfid_branch = await create_branch(db=db, branch_name="named-by-model")
        await _load(db, hfid_branch, _widget(SIZE))
        await _load(db, hfid_branch, _widget(human_friendly_id=["name__value", "model__value"]))
        widget_of_hfid_branch = await create_and_save(
            db=db, branch=hfid_branch, schema=WIDGET_KIND, name="gear", model="X2", tags=[tag.id]
        )
        label_branch = await create_branch(db=db, branch_name="labelled-model")
        await _load(db, label_branch, _widget({**MODEL, "label": MODEL_LABEL}))

        schema = registry.schema.get_schema_branch(name=default_branch.name)
        tags_id = schema.get_node(name=WIDGET_KIND).get_relationship("tags").get_id()
        await _load(
            db,
            default_branch,
            _widget(
                renamed_attribute(default_branch, WIDGET_KIND, MODEL, "hw_model"),
                relationships=[{**TAGS, "id": tags_id, "name": "markers"}],
            ),
            {"id": schema.get_node(name=RACK_KIND).get_id(), "name": "Cabinet", "namespace": "Testing"},
        )
        return RenamesOnTheDefaultBranch(
            unchanged_branch=unchanged_branch,
            hfid_branch=hfid_branch,
            label_branch=label_branch,
            tag_id=tag.id,
            widget_id=widget.id,
            rack_id=rack.id,
            widget_of_hfid_branch_id=widget_of_hfid_branch.id,
            size_id=attribute_id(branch=hfid_branch, kind=WIDGET_KIND, name="size"),
        )

    async def test_nodes_of_a_branch_with_no_change_hold_their_values_under_the_new_names(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        renames: RenamesOnTheDefaultBranch,
        dependency_provider: Provider,
    ) -> None:
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=renames.unchanged_branch,
            dependency_provider=dependency_provider,
        )

        widget = await NodeManager.get_one(db=db, branch=branch, id=renames.widget_id, raise_on_error=True)
        assert widget.get_attribute("hw_model").value == "X1"
        assert list(await widget.get_relationship("markers").get_peers(db=db)) == [renames.tag_id]
        cabinet = await NodeManager.get_one(db=db, branch=branch, id=renames.rack_id, raise_on_error=True)
        assert (cabinet.get_kind(), cabinet.get_attribute("name").value) == (CABINET_KIND, "rack-1")
        await verify_graph(db=db)

    async def test_human_friendly_id_of_the_branch_names_the_attribute_by_its_new_name(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        renames: RenamesOnTheDefaultBranch,
        dependency_provider: Provider,
    ) -> None:
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=renames.hfid_branch,
            dependency_provider=dependency_provider,
        )

        stored = await registry.schema.load_schema_from_db(db=db, branch=branch)
        widget_schema = stored.get_node(name=WIDGET_KIND, duplicate=False)
        assert widget_schema.human_friendly_id == ["name__value", "hw_model__value"]
        assert sorted(widget_schema.attribute_names) == ["hw_model", "name", "size"]
        assert widget_schema.get_attribute(name="size").id == renames.size_id
        assert registry.schema.get_schema_branch(name=branch.name).get_hash() == stored.get_hash()

        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch.name)
        assert application is not None
        assert [step.direction for step in application.steps] == [
            SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
            SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
            SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
        ]
        step_times = {step.at for step in application.steps}
        start_times = await _read_start_times_of_schema_edges(
            db=db, branch=branch, default_branch=default_branch_scope_class
        )
        assert start_times & step_times == {application.steps[2].at}

        widget = await NodeManager.get_one(
            db=db, branch=branch, id=renames.widget_of_hfid_branch_id, raise_on_error=True
        )
        assert widget.get_attribute("hw_model").value == "X2"
        assert await widget.get_hfid(db=db) == ["gear", "X2"]
        assert list(await widget.get_relationship("markers").get_peers(db=db)) == [renames.tag_id]
        await verify_graph(db=db)

    async def test_stored_operation_on_a_renamed_attribute_names_it_by_its_new_name(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        renames: RenamesOnTheDefaultBranch,
        dependency_provider: Provider,
    ) -> None:
        branch = await rebase_branch(
            db=db,
            default_branch=default_branch_scope_class,
            branch=renames.label_branch,
            dependency_provider=dependency_provider,
        )

        applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
            ranges=[AppliedSchemaChangeRange(branch=branch.name)]
        )
        [schema_change] = applied[branch.name].schema_changes
        assert [
            (operation.kind, operation.element_name, operation.property_name, operation.value)
            for operation in schema_change.operations
        ] == [(WIDGET_KIND, "hw_model", "label", MODEL_LABEL)]
        stored = await registry.schema.load_schema_from_db(db=db, branch=branch)
        assert stored.get_node(name=WIDGET_KIND, duplicate=False).get_attribute(name="hw_model").label == MODEL_LABEL
        await verify_graph(db=db)
