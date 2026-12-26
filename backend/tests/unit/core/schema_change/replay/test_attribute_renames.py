from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.replay.attribute_renames import get_attribute_renames
from infrahub.core.schema_change.replay.name_lineage import SchemaNameLineageBuilder
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    plan_two_sides,
    rename_element,
    set_element_property,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch

DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"


def test_renames_of_each_side_are_read_from_the_steps_of_that_side(equivalence_base_schema: SchemaBranch) -> None:
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[
            [rename_element(kind=DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")],
            [rename_element(kind=DEVICE, section=ATTRIBUTES, name="vendor", new_name="supplier")],
        ],
        branch_changes=[[rename_element(kind=DEVICE, section=ATTRIBUTES, name="height", new_name="rack_units")]],
    )
    assert plan.refusals == []

    lineage_builder = SchemaNameLineageBuilder()
    assert get_attribute_renames(steps=plan.default_on_branch, lineage_builder=lineage_builder) == {
        "TestingDevice": {"manufacturer": "supplier"},
        "ProfileTestingDevice": {"manufacturer": "supplier"},
        "TemplateTestingDevice": {"manufacturer": "supplier"},
    }
    assert get_attribute_renames(steps=plan.branch_on_default, lineage_builder=lineage_builder) == {
        "TestingDevice": {"height": "rack_units"},
        "ProfileTestingDevice": {"height": "rack_units"},
        "TemplateTestingDevice": {"height": "rack_units"},
    }


def test_rename_on_a_generic_is_listed_for_each_kind_that_inherits_the_attribute_and_for_their_profiles_and_templates(
    equivalence_base_schema: SchemaBranch,
) -> None:
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[
            [rename_element(kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="is_enabled")]
        ],
        branch_changes=[],
    )
    assert plan.refusals == []

    renames = get_attribute_renames(steps=plan.default_on_branch, lineage_builder=SchemaNameLineageBuilder())

    inheriting = ("TestingInterface", "TestingPhysicalInterface", "TestingVirtualInterface")
    assert renames == {
        f"{prefix}{kind}": {"enabled": "is_enabled"} for prefix in ("", "Profile", "Template") for kind in inheriting
    }


def test_steps_that_rename_no_attribute_give_no_rename(equivalence_base_schema: SchemaBranch) -> None:
    plan = plan_two_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[
            [
                set_element_property(
                    kind=DEVICE, section=ATTRIBUTES, name="height", property_name="label", value="Rack units"
                )
            ]
        ],
        branch_changes=[],
    )
    assert plan.refusals == []

    assert get_attribute_renames(steps=plan.default_on_branch, lineage_builder=SchemaNameLineageBuilder()) == {}
    assert get_attribute_renames(steps=plan.branch_on_default, lineage_builder=SchemaNameLineageBuilder()) == {}
