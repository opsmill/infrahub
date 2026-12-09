"""The merge of a branch that swaps the names of two attributes in three schema loads, through a temporary name."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from fast_depends import dependency_provider as provider

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.database.validation import verify_graph
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.schema_load import store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import WIDGET_KIND, WIDGET_NAME, merge_with_the_components_of_a_merge, widget_file

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "swap-of-two-names"
USER_ID = "merge-user"
SPEED: dict[str, Any] = {"name": "speed", "kind": "Text", "optional": True}
BANDWIDTH: dict[str, Any] = {"name": "bandwidth", "kind": "Text", "optional": True}


@dataclass(frozen=True)
class MergedSwap:
    """The default branch after the merge, the IDs that its attributes had before the branch, and the widgets."""

    default_branch: Branch
    attribute_ids: dict[str, str]
    """The ID of each attribute of the widget kind, by its name before the branch."""

    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""


async def _rename(db: InfrahubDatabase, branch: Branch, name: str, new_name: str) -> None:
    """Load the widget kind on the branch with one of its attributes renamed by its ID, and the others as they are."""
    widget = registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND, duplicate=False)
    assert name in widget.attribute_names
    attributes = [
        {
            "id": attribute.get_id(),
            "name": new_name if attribute.name == name else attribute.name,
            "kind": attribute.kind,
            "optional": attribute.optional,
            "unique": attribute.unique,
        }
        for attribute in widget.attributes
        if not attribute.inherited
    ]
    await load_schema_file(db=db, branch=branch, schema_file=widget_file(attributes))


class TestMergeOfASwapOfTwoAttributeNamesAcrossThreeLoads:
    """The branch renames `speed` to `tmp`, then `bandwidth` to `speed`, then `tmp` to `bandwidth`, one load each.

    Each value stays with the attribute that it was set on, whatever name the swap gives that attribute. The
    sprocket and the cog were created on the default branch before the branch, and the branch sets the cog's `speed`
    after the last load. The gear was created on the default branch after the branch, and the pinion on the branch
    after the last load.
    """

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def merged_swap(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider: Provider,
    ) -> MergedSwap:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME, SPEED, BANDWIDTH]))
        widget_schema = registry.schema.get_schema_branch(name=default_branch.name).get(
            name=WIDGET_KIND, duplicate=False
        )
        attribute_ids = {
            name: widget_schema.get_attribute(name=name).get_id() for name in ("name", "speed", "bandwidth")
        }

        sprocket = await create_and_save(
            db=db,
            branch=default_branch,
            schema=WIDGET_KIND,
            name="sprocket",
            speed="sprocket speed",
            bandwidth="sprocket bandwidth",
        )
        cog = await create_and_save(
            db=db, branch=default_branch, schema=WIDGET_KIND, name="cog", speed="cog speed", bandwidth="cog bandwidth"
        )
        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        gear = await create_and_save(
            db=db,
            branch=default_branch,
            schema=WIDGET_KIND,
            name="gear",
            speed="gear speed",
            bandwidth="gear bandwidth",
        )

        await _rename(db=db, branch=branch, name="speed", new_name="tmp")
        await _rename(db=db, branch=branch, name="bandwidth", new_name="speed")
        await _rename(db=db, branch=branch, name="tmp", new_name="bandwidth")

        cog_on_branch = await NodeManager.get_one(db=db, branch=branch, id=cog.id, raise_on_error=True)
        cog_on_branch.speed.value = "cog speed set on the branch"
        await cog_on_branch.save(db=db)
        pinion = await create_and_save(
            db=db, branch=branch, schema=WIDGET_KIND, name="pinion", speed="pinion speed", bandwidth="pinion bandwidth"
        )

        await merge_with_the_components_of_a_merge(
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )
        return MergedSwap(
            default_branch=default_branch,
            attribute_ids=attribute_ids,
            widget_ids={"sprocket": sprocket.id, "cog": cog.id, "gear": gear.id, "pinion": pinion.id},
        )

    async def test_default_branch_schema_gives_each_attribute_the_name_of_the_other(
        self, db: InfrahubDatabase, merged_swap: MergedSwap
    ) -> None:
        default_branch = merged_swap.default_branch
        ids = merged_swap.attribute_ids
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)

        for schema in (stored_schema, registry.schema.get_schema_branch(name=default_branch.name)):
            widget = schema.get(name=WIDGET_KIND, duplicate=False)
            assert {attribute.name: attribute.id for attribute in widget.attributes if not attribute.inherited} == {
                "name": ids["name"],
                "speed": ids["bandwidth"],
                "bandwidth": ids["speed"],
            }

    async def test_default_branch_reads_each_value_under_the_new_name_of_its_attribute(
        self, db: InfrahubDatabase, merged_swap: MergedSwap
    ) -> None:
        widgets = await NodeManager.get_many(
            db=db, branch=merged_swap.default_branch, ids=list(merged_swap.widget_ids.values())
        )

        assert {
            name: (widgets[widget_id].speed.value, widgets[widget_id].bandwidth.value)
            for name, widget_id in merged_swap.widget_ids.items()
        } == {
            "sprocket": ("sprocket bandwidth", "sprocket speed"),
            "cog": ("cog speed set on the branch", "cog speed"),
            "gear": ("gear bandwidth", "gear speed"),
            "pinion": ("pinion speed", "pinion bandwidth"),
        }

    async def test_graph_is_valid(self, db: InfrahubDatabase, merged_swap: MergedSwap) -> None:
        await verify_graph(db=db, kinds=[WIDGET_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
