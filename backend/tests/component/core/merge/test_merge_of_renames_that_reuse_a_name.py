"""The merge of schema changes that give an attribute a name that another attribute of the kind had before."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import NULL_VALUE
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeValidationResult
from infrahub.database.validation import verify_graph
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.default_branch_changes import (
    CABLE_KIND,
    DOCUMENTATION,
    GADGET_KIND,
    LATER_ATTRIBUTE_CASES,
    SITE_KIND,
    VALUES_MESSAGE,
    LaterAttributeCase,
    change_the_schema_of_the_nodes_of_a_branch,
    read_attribute_values,
)
from tests.helpers.schema_load import store_default_branch_schema, widget_file
from tests.node_creation import create_and_save

from .helpers import (
    WIDGET_KIND,
    WIDGET_NAME,
    FinalValidation,
    merge_with_the_components_of_a_merge,
    read_final_validations,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "swap-of-two-names"
USER_ID = "merge-user"
SPEED: dict[str, Any] = {"name": "speed", "kind": "Text", "optional": True}
BANDWIDTH: dict[str, Any] = {"name": "bandwidth", "kind": "Text", "optional": True}
VENDOR: dict[str, Any] = {"name": "vendor", "kind": "Text", "optional": True}
MAKER: dict[str, Any] = {**VENDOR, "name": "maker"}
MODEL: dict[str, Any] = {"name": "model", "kind": "Text", "optional": True}
VENDOR_BRANCH = "vendor-renamed-then-added"
MODEL_BRANCH = "model-removed-then-added"
UNCHANGED_SCHEMA_BRANCH = "nodes-of-a-changed-schema"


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
    async def merged_swap(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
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
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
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


@dataclass(frozen=True)
class MergedReuses:
    """The default branch after the merge of both branches, and the widgets."""

    default_branch: Branch
    widget_ids: dict[str, str]
    """The ID of each widget, by its name."""


async def _attribute_values(
    db: InfrahubDatabase, default_branch: Branch, widget_ids: dict[str, str], names: tuple[str, ...]
) -> dict[str, tuple[Any, ...]]:
    """Return the values of these attributes of each widget on the default branch, by the name of the widget."""
    widgets = await NodeManager.get_many(db=db, branch=default_branch, ids=list(widget_ids.values()))
    return {
        name: tuple(widgets[widget_id].get_attribute(attribute).value for attribute in names)
        for name, widget_id in widget_ids.items()
    }


class TestMergeOfAttributesAddedUnderANameThatTheBranchFreed:
    """The first branch renames `vendor` to `maker`, then adds another `vendor`.

    After its merge, the second branch removes `model`, then adds `model` as a number.

    The sprocket and the cog were created on the default branch before the first branch, the gear on the default
    branch after the first branch, and the pinion on the default branch after the second branch.
    """

    @pytest.fixture(scope="class")
    async def merged_reuses(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedReuses:
        default_branch = default_branch_scope_class
        await store_default_branch_schema(db=db, default_branch=default_branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME, VENDOR, MODEL]))
        sprocket = await create_and_save(
            db=db, branch=default_branch, schema=WIDGET_KIND, name="sprocket", vendor="acme", model="X1"
        )
        cog = await create_and_save(
            db=db, branch=default_branch, schema=WIDGET_KIND, name="cog", vendor="globex", model="X2"
        )

        vendor_branch = await create_branch(branch_name=VENDOR_BRANCH, db=db)
        await _rename(db=db, branch=vendor_branch, name="vendor", new_name="maker")
        await load_schema_file(
            db=db, branch=vendor_branch, schema_file=widget_file([WIDGET_NAME, MAKER, MODEL, VENDOR])
        )
        gear = await create_and_save(db=db, branch=default_branch, schema=WIDGET_KIND, name="gear", vendor="initech")
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=vendor_branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )

        model_branch = await create_branch(branch_name=MODEL_BRANCH, db=db)
        await load_schema_file(
            db=db,
            branch=model_branch,
            schema_file=widget_file([WIDGET_NAME, MAKER, VENDOR, {**MODEL, "state": "absent"}]),
        )
        await load_schema_file(
            db=db,
            branch=model_branch,
            schema_file=widget_file([WIDGET_NAME, MAKER, VENDOR, {**MODEL, "kind": "Number"}]),
        )
        pinion = await create_and_save(db=db, branch=default_branch, schema=WIDGET_KIND, name="pinion", model="X6")
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=model_branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )
        return MergedReuses(
            default_branch=default_branch,
            widget_ids={"sprocket": sprocket.id, "cog": cog.id, "gear": gear.id, "pinion": pinion.id},
        )

    async def test_renamed_attribute_holds_the_earlier_values_and_the_attribute_added_under_its_old_name_is_empty(
        self, db: InfrahubDatabase, merged_reuses: MergedReuses
    ) -> None:
        widget_ids = {name: merged_reuses.widget_ids[name] for name in ("sprocket", "cog", "gear")}

        assert await _attribute_values(
            db=db, default_branch=merged_reuses.default_branch, widget_ids=widget_ids, names=("maker", "vendor")
        ) == {"sprocket": ("acme", None), "cog": ("globex", None), "gear": ("initech", None)}

    async def test_attribute_removed_then_added_with_another_kind_has_the_kind_of_the_addition_and_no_value(
        self, db: InfrahubDatabase, merged_reuses: MergedReuses
    ) -> None:
        default_branch = merged_reuses.default_branch
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)

        for schema in (stored_schema, registry.schema.get_schema_branch(name=default_branch.name)):
            assert schema.get(name=WIDGET_KIND, duplicate=False).get_attribute(name="model").kind == "Number"
        assert await _attribute_values(
            db=db, default_branch=default_branch, widget_ids=merged_reuses.widget_ids, names=("model",)
        ) == {"sprocket": (None,), "cog": (None,), "gear": (None,), "pinion": (None,)}

    async def test_final_check_reads_the_removal_and_the_addition_as_one_change_of_kind(
        self, db: InfrahubDatabase, merged_reuses: MergedReuses
    ) -> None:
        assert await read_final_validations(db=db, branch_name=MODEL_BRANCH) == [
            FinalValidation(
                constraint_name="attribute.kind.update",
                path="schema/TestingWidget/model/kind",
                result=SchemaChangeValidationResult.PASSED,
            )
        ]


@dataclass(frozen=True)
class MergedNodes:
    """The default branch after the merge, and the ID of the node of each kind."""

    default_branch: Branch
    node_ids: dict[str, str]


class TestMergeAfterTheDefaultBranchGaveANameToAnotherAttribute:
    """The default branch changed the schema of the nodes that the branch changed, and set the attributes that it added."""

    @pytest.fixture(scope="class")
    async def merged_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        dependency_provider_scope_class: Provider,
    ) -> MergedNodes:
        nodes = await change_the_schema_of_the_nodes_of_a_branch(
            db=db, default_branch=default_branch_scope_class, branch_name=UNCHANGED_SCHEMA_BRANCH
        )
        await merge_with_the_components_of_a_merge(
            db=db,
            branch=nodes.branch,
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider_scope_class,
            user_id=USER_ID,
        )
        return MergedNodes(default_branch=default_branch_scope_class, node_ids=nodes.node_ids)

    @pytest.mark.parametrize(
        "case",
        [
            pytest.param(
                case,
                id=case.name,
                marks=pytest.mark.xfail(
                    strict=True,
                    raises=pytest.RaisesExc(AssertionError, match=rf"^{VALUES_MESSAGE}\n"),
                    reason=case.actual_behavior,
                ),
            )
            for case in LATER_ATTRIBUTE_CASES
        ],
    )
    async def test_node_that_the_branch_changed_keeps_the_values_of_the_default_branch(
        self, db: InfrahubDatabase, merged_nodes: MergedNodes, case: LaterAttributeCase
    ) -> None:
        values = await read_attribute_values(
            db=db,
            branch=merged_nodes.default_branch,
            node_id=merged_nodes.node_ids[case.kind],
            attribute_name=case.attribute_name,
        )

        assert values == case.values, VALUES_MESSAGE

    @pytest.mark.xfail(
        strict=True,
        raises=pytest.RaisesExc(AssertionError, match=rf"^{VALUES_MESSAGE}\n"),
        reason=(
            "the merge migrates the nodes that the diff of the branch lists, and the diff lists no node of a "
            "branch-agnostic kind"
        ),
    )
    async def test_branch_agnostic_node_of_the_branch_gets_the_attribute_that_the_default_branch_added(
        self, db: InfrahubDatabase, merged_nodes: MergedNodes
    ) -> None:
        values = await read_attribute_values(
            db=db,
            branch=merged_nodes.default_branch,
            node_id=merged_nodes.node_ids[SITE_KIND],
            attribute_name="size",
        )

        assert values == [3], VALUES_MESSAGE

    async def test_kind_added_on_the_branch_gets_the_property_that_the_default_branch_added_to_every_kind(
        self, db: InfrahubDatabase, merged_nodes: MergedNodes
    ) -> None:
        default_branch = merged_nodes.default_branch
        kind_id = registry.schema.get_schema_branch(name=default_branch.name).get_node(name=GADGET_KIND).get_id()

        assert await read_attribute_values(
            db=db, branch=default_branch, node_id=kind_id, attribute_name=DOCUMENTATION
        ) == [NULL_VALUE]

    async def test_graph_is_valid(self, db: InfrahubDatabase, merged_nodes: MergedNodes) -> None:
        await verify_graph(db=db, kinds=[CABLE_KIND, SITE_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
