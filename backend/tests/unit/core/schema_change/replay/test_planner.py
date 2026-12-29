from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import RelationshipCardinality, RelationshipKind
from infrahub.core.rebase.refusals import REBASE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema import RelationshipSchema
from infrahub.core.schema.attribute_parameters import (
    NumberAttributeParameters,
    NumberPoolParameters,
    TextAttributeParameters,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaOperationNodeType,
)
from infrahub.core.schema_change.factory import build_schema_replay_planner
from infrahub.core.schema_change.replay.conflict_resolutions import (
    ConflictSide,
    SchemaConflictResolutions,
    SchemaPropertyResolution,
)
from infrahub.core.schema_change.replay.deciders.conflict import MERGE_UNRESOLVED_CONFLICT_ADVICE
from infrahub.core.schema_change.replay.planner import PlannedStep, SchemaReplayPlan
from tests.helpers.schema import LOCATION_SCHEMA
from tests.unit.core.schema_change.helpers import ItemCauses, ItemType, derived, item_causes, stated
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    BRANCH_FIRST_VERSION,
    DEFAULT_BRANCH_FIRST_VERSION,
    RELATIONSHIPS,
    StepSummary,
    add_element,
    add_kind,
    attribute_key,
    kind_key,
    remove_element,
    remove_kind,
    rename_element,
    rename_kind,
    schema_after,
    schema_changes_of_both_sides,
    set_element_property,
    set_kind_property,
    side_schema_changes,
    stored_schema_change,
    summarize_steps,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange

DEVICE = "TestingDevice"
INTERFACE = "TestingInterface"
TAG = "TestingTag"
LABEL = "TestingLabel"
MARKER = "TestingMarker"
RACK = "TestingRack"
CABINET = "TestingCabinet"
SFP = "TestingSfp"
INTERFACE_HOLDER = "TestingInterfaceHolder"
CHASSIS = "TestingChassis"
SHELF = "TestingShelf"
PHYSICAL_INTERFACE = "TestingPhysicalInterface"
PHYSICAL_PORT = "TestingPhysicalPort"
LAG_INTERFACE = "TestingLagInterface"
PLUGGABLE = "TestingPluggable"
LOCATION = "TestingLocation"
CONTINENT = "TestingContinent"
COUNTRY = "TestingCountry"
NATION = "TestingNation"
SITE = "TestingSite"
CITY = "TestingCity"
EQUIPMENT = "TestingEquipment"
VIRTUAL_INTERFACE = "TestingVirtualInterface"
TESTING_NAMESPACE = "Testing"
BASE_TESTING_KINDS = frozenset({DEVICE, INTERFACE, INTERFACE_HOLDER, PHYSICAL_INTERFACE, VIRTUAL_INTERFACE, SFP, TAG})
"""The kinds and generics of the namespace `Testing` in the schema that both sides start from."""

DEFAULT_ON_BRANCH = SchemaChangeStepDirection.DEFAULT_ON_BRANCH
BRANCH_ON_DEFAULT = SchemaChangeStepDirection.BRANCH_ON_DEFAULT

NO_CONFLICT = SchemaConflictResolutions()


@dataclass(frozen=True)
class Sides:
    """The schema that both sides started from, and the schema and the schema changes of each side now."""

    base_schema: SchemaBranch
    default_branch_schema: SchemaBranch
    branch_schema: SchemaBranch
    default_branch_changes: list[StoredSchemaChange]
    branch_changes: list[StoredSchemaChange]


def build_sides(
    *,
    base_schema: SchemaBranch,
    default_branch_changes: Sequence[Sequence[SchemaOperation]],
    branch_changes: Sequence[Sequence[SchemaOperation]],
) -> Sides:
    default_branch_schema_changes, branch_schema_changes = schema_changes_of_both_sides(
        default_branch_changes, branch_changes
    )
    return Sides(
        base_schema=base_schema,
        default_branch_schema=schema_after(schema=base_schema, schema_changes=default_branch_schema_changes),
        branch_schema=schema_after(schema=base_schema, schema_changes=branch_schema_changes),
        default_branch_changes=default_branch_schema_changes,
        branch_changes=branch_schema_changes,
    )


def plan_sides(sides: Sides, resolutions: SchemaConflictResolutions = NO_CONFLICT) -> SchemaReplayPlan:
    return build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=sides.base_schema,
        default_branch_schema=sides.default_branch_schema,
        branch_schema=sides.branch_schema,
        default_branch_changes=sides.default_branch_changes,
        branch_changes=sides.branch_changes,
        resolutions=resolutions,
    )


def device_attribute(name: str, kind: str, **properties: str | bool) -> SchemaOperation:
    return add_element(
        kind=DEVICE, section=ATTRIBUTES, definition={"name": name, "kind": kind, "optional": True, **properties}
    )


def set_device_attribute(name: str, property_name: str, value: str | bool | int) -> SchemaOperation:
    return set_element_property(kind=DEVICE, section=ATTRIBUTES, name=name, property_name=property_name, value=value)


def rename_device_attribute(name: str, new_name: str) -> SchemaOperation:
    return rename_element(kind=DEVICE, section=ATTRIBUTES, name=name, new_name=new_name)


def remove_device_attribute(name: str) -> SchemaOperation:
    return remove_element(kind=DEVICE, section=ATTRIBUTES, name=name)


def applied(*operations: SchemaOperation, positions: Sequence[int] | None = None) -> StepSummary:
    """Return a step that applies these operations and leaves none out, stored at these positions or from 0."""
    return StepSummary(
        operations=list(operations),
        operation_positions=list(range(len(operations))) if positions is None else list(positions),
    )


def left_out(*reasons: SchemaChangeLeftOutReason) -> StepSummary:
    """Return a step that leaves out every one of its operations, each for its reason, in stored order."""
    return StepSummary(left_out=list(enumerate(reasons)))


@dataclass(frozen=True)
class PlanCase:
    name: str
    default_branch_changes: list[list[SchemaOperation]]
    branch_changes: list[list[SchemaOperation]]
    default_on_branch: list[StepSummary]
    branch_on_default: list[StepSummary]
    resolutions: tuple[SchemaPropertyResolution, ...] = ()
    final_attribute_kinds: dict[str, str] | None = None
    """When given, the plan has no refusal and the kind of each of these attributes of the device in its final schema is this."""
    final_attribute_texts: dict[str, tuple[str | None, str | None]] | None = None
    """When given, the label and the description of each of these attributes of the device in the final schema."""
    final_kinds: frozenset[str] | None = None
    """When given, the plan has no refusal and these are the kinds and generics of the namespace `Testing` in its final schema."""
    final_attributes: dict[tuple[str, str], str | None] | None = None
    """When given, the kind of each of these attributes, by its kind and its name, in the final schema; `None` when it has none."""
    final_relationships: dict[tuple[str, str], tuple[str, str | None] | None] | None = None
    """When given, the peer and the identifier of each of these relationships, by its kind and its name, in the final schema.

    `None` when the final schema has no such relationship.
    """


REMOVE_WEIGHT = remove_device_attribute("weight")
LABEL_WEIGHT = set_device_attribute("weight", "label", "Mass")
LABEL_HEIGHT = set_device_attribute("height", "label", "Rack units")
REMOVE_TAG = remove_kind(kind=TAG)
LABEL_TAG_DESCRIPTION = set_element_property(
    kind=TAG, section=ATTRIBUTES, name="description", property_name="label", value="Summary"
)

WEIGHT_REMOVED_ON_DEFAULT_BRANCH_REFUSAL = (
    "The default branch removed the attribute 'weight' of 'TestingDevice', which the branch changed. "
    "Remove it on the branch as well."
)
WEIGHT_REMOVED_ON_BRANCH_REFUSAL = (
    "The branch removed the attribute 'weight' of 'TestingDevice', which the default branch changed. "
    "Remove it on the default branch as well, or make the branch's changes again on a new branch without the "
    "removal."
)
TAG_REMOVED_ON_DEFAULT_BRANCH_REFUSAL = (
    "The default branch removed the kind 'TestingTag', which the branch changed. Remove it on the branch as well."
)
IDENTIFY_DEVICES_BY_NAME_AND_WEIGHT = set_kind_property(
    kind=DEVICE, property_name="human_friendly_id", value=["name__value", "weight__value"]
)
HUMAN_FRIENDLY_ID_THAT_NAMES_A_REMOVED_ATTRIBUTE_REFUSAL = (
    "TestingDevice.human_friendly_id: weight__value is invalid on schema TestingDevice. Make the branch's changes "
    "again on a new branch, which starts with the current schema of the default branch."
)

REMOVAL_CASES: list[PlanCase] = [
    PlanCase(
        name="attribute_removed_on_the_default_branch_that_the_human_friendly_id_of_the_branch_names",
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[IDENTIFY_DEVICES_BY_NAME_AND_WEIGHT]],
        default_on_branch=[applied(REMOVE_WEIGHT)],
        branch_on_default=[
            StepSummary(
                operations=[IDENTIFY_DEVICES_BY_NAME_AND_WEIGHT],
                operation_positions=[0],
                refusal=HUMAN_FRIENDLY_ID_THAT_NAMES_A_REMOVED_ATTRIBUTE_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="attribute_removed_on_both_sides",
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[REMOVE_WEIGHT]],
        default_on_branch=[left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH)],
        branch_on_default=[left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH)],
    ),
    PlanCase(
        name="attribute_that_the_default_branch_removed_changed_then_removed_on_the_branch",
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[LABEL_WEIGHT, LABEL_HEIGHT], [REMOVE_WEIGHT]],
        default_on_branch=[left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH)],
        branch_on_default=[
            StepSummary(
                operations=[LABEL_HEIGHT],
                operation_positions=[1],
                left_out=[(0, SchemaChangeLeftOutReason.REMOVED_ON_DEFAULT_BRANCH)],
            ),
            left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH),
        ],
    ),
    PlanCase(
        name="attribute_that_the_branch_removed_changed_then_removed_on_the_default_branch",
        default_branch_changes=[[LABEL_WEIGHT, LABEL_HEIGHT], [REMOVE_WEIGHT]],
        branch_changes=[[REMOVE_WEIGHT]],
        default_on_branch=[
            StepSummary(
                operations=[LABEL_HEIGHT],
                operation_positions=[1],
                left_out=[(0, SchemaChangeLeftOutReason.REMOVED_ON_BRANCH)],
            ),
            left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH),
        ],
        branch_on_default=[left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH)],
    ),
    PlanCase(
        name="attribute_that_the_default_branch_removed_changed_on_the_branch_with_no_later_removal",
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[LABEL_HEIGHT], [LABEL_WEIGHT], [LABEL_TAG_DESCRIPTION]],
        default_on_branch=[applied(REMOVE_WEIGHT)],
        branch_on_default=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[LABEL_WEIGHT], operation_positions=[0], refusal=WEIGHT_REMOVED_ON_DEFAULT_BRANCH_REFUSAL
            ),
            StepSummary(operations=[LABEL_TAG_DESCRIPTION], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_that_the_branch_removed_changed_on_the_default_branch",
        default_branch_changes=[[LABEL_WEIGHT], [LABEL_HEIGHT]],
        branch_changes=[[REMOVE_WEIGHT]],
        default_on_branch=[
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], refusal=WEIGHT_REMOVED_ON_BRANCH_REFUSAL),
            StepSummary(operations=[LABEL_HEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(REMOVE_WEIGHT)],
    ),
    PlanCase(
        name="attribute_of_a_kind_that_the_default_branch_removed_changed_on_the_branch",
        default_branch_changes=[[REMOVE_TAG]],
        branch_changes=[[LABEL_TAG_DESCRIPTION]],
        default_on_branch=[applied(REMOVE_TAG)],
        branch_on_default=[
            StepSummary(
                operations=[LABEL_TAG_DESCRIPTION],
                operation_positions=[0],
                refusal=TAG_REMOVED_ON_DEFAULT_BRANCH_REFUSAL,
            )
        ],
    ),
]

ASSET_TAG_TEXT = device_attribute("asset_tag", "Text")
ASSET_TAG_NUMBER = device_attribute("asset_tag", "Number")
ASSET_TAG_NUMBER_LABELLED_TAG = device_attribute("asset_tag", "Number", label="Tag")
TAG_NUMBER_LABELLED_TAG = device_attribute("tag", "Number", label="Tag")
TAG_NUMBER = device_attribute("tag", "Number")
TAG_TEXT = device_attribute("tag", "Text")
IDENTIFY_DEVICES_BY_ASSET_TAG = set_kind_property(
    kind=DEVICE, property_name="human_friendly_id", value=["asset_tag__value"]
)
IDENTIFY_DEVICES_BY_TAG = set_kind_property(kind=DEVICE, property_name="human_friendly_id", value=["tag__value"])
IDENTIFY_DEVICES_BY_ASSET_TAG_AND_NAME = set_kind_property(
    kind=DEVICE, property_name="human_friendly_id", value=["asset_tag__value", "name__value"]
).model_copy(update={"previous_value": ["asset_tag__value"]})
IDENTIFY_DEVICES_BY_TAG_AND_NAME = set_kind_property(
    kind=DEVICE, property_name="human_friendly_id", value=["tag__value", "name__value"]
).model_copy(update={"previous_value": ["tag__value"]})
LABEL_ASSET_TAG = set_device_attribute("asset_tag", "label", "Tag")
LABEL_TAG = set_device_attribute("tag", "label", "Tag")
ASSET_TAG_KIND_TEXT = set_device_attribute("asset_tag", "kind", "Text")
REMOVE_ASSET_TAG = remove_device_attribute("asset_tag")
RENAME_ASSET_TAG_TO_TAG = rename_device_attribute("asset_tag", "tag")
DESCRIBE_TAG = set_device_attribute("tag", "description", "The tag of the device")
WEIGHT_TEXT = device_attribute("weight", "Text")
VENDOR_TEXT = device_attribute("vendor", "Text")
RENAME_MANUFACTURER_TO_VENDOR = rename_device_attribute("manufacturer", "vendor")
RENAME_WEIGHT_TO_MASS = rename_device_attribute("weight", "mass")
RENAME_ASSET_TAG_TO_WEIGHT = rename_device_attribute("asset_tag", "weight")
RENAME_ASSET_TAG_TO_VENDOR = rename_device_attribute("asset_tag", "vendor")
REMOVE_MANUFACTURER = remove_device_attribute("manufacturer")
RENAME_DEVICE_TO_EQUIPMENT = rename_kind(kind=DEVICE, namespace="Testing", name="Equipment")
EQUIPMENT_ASSET_TAG_TEXT = add_element(
    kind=EQUIPMENT, section=ATTRIBUTES, definition={"name": "asset_tag", "kind": "Text", "optional": True}
)
RENAME_EQUIPMENT_WEIGHT_TO_MASS = rename_element(kind=EQUIPMENT, section=ATTRIBUTES, name="weight", new_name="mass")
RENAME_EQUIPMENT_ASSET_TAG_TO_WEIGHT = rename_element(
    kind=EQUIPMENT, section=ATTRIBUTES, name="asset_tag", new_name="weight"
)
ADD_RACK = add_kind(
    kind=RACK, definition={"name": "Rack", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]}
)
ADD_CABINET = add_kind(
    kind=CABINET,
    definition={"name": "Cabinet", "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
)
RENAME_RACK_TO_CABINET = rename_kind(kind=RACK, namespace="Testing", name="Cabinet")
RACK_TAGS: dict[str, JsonValue] = {
    "name": "tags",
    "peer": TAG,
    "cardinality": "many",
    "optional": True,
    "identifier": "testingrack__testingtag",
}
ADD_RACK_WITH_TAGS = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_TAGS],
    },
)
ADD_CABINET_WITH_THE_TAGS_OF_THE_RACK = add_kind(
    kind=CABINET,
    definition={
        "name": "Cabinet",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_TAGS],
    },
)
RENAME_RACK_TO_TAG = rename_kind(kind=RACK, namespace="Testing", name="Tag")
RENAME_TAG_TO_MARKER = rename_kind(kind=TAG, namespace="Testing", name="Marker")
TAG_SUMMARY_TEXT = add_element(
    kind=TAG, section=ATTRIBUTES, definition={"name": "summary", "kind": "Text", "optional": True}
)
TAG_SUMMARY_NUMBER = add_element(
    kind=TAG, section=ATTRIBUTES, definition={"name": "summary", "kind": "Number", "optional": True}
)
TAG_REMOVED_ON_BRANCH_REFUSAL = (
    "The branch removed the kind 'TestingTag', which the default branch changed. Remove it on the default branch as "
    "well, or make the branch's changes again on a new branch without the removal."
)

ADD_LABELLED_RACK = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "label": "Cabinet",
        "attributes": [{"name": "name", "kind": "Text"}],
    },
)
ADD_RACK_WITH_A_TEXT_SERIAL = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "serial", "kind": "Text", "optional": True}],
    },
)
ADD_RACK_WITH_A_NUMBER_SERIAL = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "serial", "kind": "Number", "optional": True}],
    },
)
RACK_SERIAL_KIND_TEXT = set_element_property(
    kind=RACK, section=ATTRIBUTES, name="serial", property_name="kind", value="Text"
)
ADD_RACK_WITH_A_COUNTER = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [
            {"name": "name", "kind": "Text"},
            {
                "name": "counter",
                "kind": "NumberPool",
                "read_only": True,
                "parameters": {"start_range": 1, "end_range": 100},
            },
        ],
    },
)
RACK_HEIGHT = add_element(kind=RACK, section=ATTRIBUTES, definition={"name": "height", "kind": "Number"})
DEVICE_LABELS = add_element(
    kind=DEVICE,
    section=RELATIONSHIPS,
    definition={"name": "labels", "peer": TAG, "kind": "Generic", "optional": True, "cardinality": "many"},
)
REMOVE_DEVICE_LABELS = remove_element(kind=DEVICE, section=RELATIONSHIPS, name="labels")
REMOVE_RACK = remove_kind(kind=RACK)
CABINET_HEIGHT = add_element(kind=CABINET, section=ATTRIBUTES, definition={"name": "height", "kind": "Number"})
RACK_SFPS: dict[str, JsonValue] = {
    "name": "sfps",
    "peer": SFP,
    "cardinality": "many",
    "optional": True,
    "identifier": "testingrack__testingsfp",
}
ADD_RACK_WITH_SFPS = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_SFPS],
    },
)
ADD_TAG_WITH_THE_SFPS_OF_THE_RACK = add_kind(
    kind=TAG,
    definition={
        "name": "Tag",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_SFPS],
    },
)
RENAME_TAG_TO_RACK = rename_kind(kind=TAG, namespace="Testing", name="Rack")
ADD_LABELLED_RACK_WITH_TAGS = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "label": "Enclosure",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_TAGS],
    },
)
ADD_LABELLED_CABINET_WITH_THE_TAGS_OF_THE_RACK = add_kind(
    kind=CABINET,
    definition={
        "name": "Cabinet",
        "namespace": "Testing",
        "label": "Enclosure",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [RACK_TAGS],
    },
)

ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches added the attribute 'asset_tag' of 'TestingDevice'. Remove it on the branch, or rename it on the "
    "branch."
)
TAG_ADDED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches added the attribute 'tag' of 'TestingDevice'. Remove it on the branch, or rename it on the branch."
)
WEIGHT_ADDED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches added the attribute 'weight' of 'TestingDevice'. Remove it on the branch, or rename it on the "
    "branch."
)
LABELS_ADDED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches added the relationship 'labels' of 'TestingDevice'. Remove it on the branch."
)
RACK_ADDED_WITH_A_DIFFERENT_DEFINITION_REFUSAL = (
    "Both branches added the kind 'TestingRack' with different values of: attributes, label. Set the same values on "
    "the branch, or rename the kind on the branch."
)
REMOVE_VENDOR = remove_device_attribute("vendor")
RENAME_PART_NUMBER_TO_VENDOR = rename_device_attribute("part_number", "vendor")
REMOVE_PART_NUMBER = remove_device_attribute("part_number")
PART_NUMBER_REMOVED_ON_BRANCH_REFUSAL = (
    "The branch removed the attribute 'part_number' of 'TestingDevice', which the default branch changed. Remove it "
    "on the default branch as well, or make the branch's changes again on a new branch without the removal."
)
RENAME_VENDOR_TO_SUPPLIER = rename_device_attribute("vendor", "supplier")
SUPPLIER_TEXT = device_attribute("supplier", "Text")
RENAME_SPARE_SFPS_TO_LABELS = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", new_name="labels")
RENAME_LABELS_TO_MARKS = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="labels", new_name="marks")
DEVICE_MARKS = add_element(
    kind=DEVICE,
    section=RELATIONSHIPS,
    definition={"name": "marks", "peer": TAG, "kind": "Generic", "optional": True, "cardinality": "many"},
)
VENDOR_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL = (
    "The branch added the attribute 'vendor' of 'TestingDevice', and the default branch renamed the attribute "
    "'manufacturer' of 'TestingDevice' to 'vendor'. Remove 'vendor' on the branch, or rename it on the branch."
)
VENDOR_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL = (
    "The branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the default branch added the "
    "attribute 'vendor' of 'TestingDevice'. Make the branch's changes again on a new branch without the rename."
)
LABELS_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL = (
    "The branch added the relationship 'labels' of 'TestingDevice', and the default branch renamed the relationship "
    "'spare_sfps' of 'TestingDevice' to 'labels'. Remove 'labels' on the branch, or rename it on the branch."
)
LABELS_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL = (
    "The branch renamed the relationship 'spare_sfps' of 'TestingDevice' to 'labels', and the default branch added the "
    "relationship 'labels' of 'TestingDevice'. Make the branch's changes again on a new branch without the rename."
)
ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_WEIGHT_REFUSAL = (
    "The branch added the attribute 'asset_tag' of 'TestingDevice' while it still had the attribute 'weight' of "
    "'TestingDevice', then renamed 'asset_tag' to 'weight'. Make the branch's changes again on a new branch, and "
    "rename or remove 'weight' before adding 'asset_tag'."
)
ASSET_TAG_RENAMED_ON_THE_DEFAULT_BRANCH_TO_THE_NAME_OF_WEIGHT_REFUSAL = (
    "The default branch added the attribute 'asset_tag' of 'TestingDevice' while it still had the attribute 'weight' "
    "of 'TestingDevice', then renamed 'asset_tag' to 'weight'. Remove 'asset_tag' on the branch, or rename it on the "
    "branch."
)
ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_WEIGHT_OF_A_RENAMED_KIND_REFUSAL = (
    "The branch added the attribute 'asset_tag' of 'TestingEquipment' while it still had the attribute 'weight' of "
    "'TestingEquipment', then renamed 'asset_tag' to 'weight'. Make the branch's changes again on a new branch, and "
    "rename or remove 'weight' before adding 'asset_tag'."
)
ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_THAT_THE_DEFAULT_BRANCH_GAVE_MANUFACTURER_REFUSAL = (
    "The branch added the attribute 'asset_tag' of 'TestingDevice' while it still had the attribute 'manufacturer' of "
    "'TestingDevice', which the default branch renamed to 'vendor', then renamed 'asset_tag' to 'vendor'. Make the "
    "branch's changes again on a new branch, and rename or remove 'manufacturer' before adding 'asset_tag'."
)
MANUFACTURER_REMOVED_ON_BRANCH_REFUSAL = (
    "The branch removed the attribute 'manufacturer' of 'TestingDevice', which the default branch changed. Remove it "
    "on the default branch as well, or make the branch's changes again on a new branch without the removal."
)
RACK_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_TAG_REFUSAL = (
    "The branch added the kind 'TestingRack' while it still had the kind 'TestingTag', then renamed 'TestingRack' to "
    "'TestingTag'. Make the branch's changes again on a new branch, and rename or remove 'TestingTag' before adding "
    "'TestingRack'."
)
ADD_RACK_IN_A_CABINET = add_kind(
    kind=RACK,
    definition={
        "name": "Rack",
        "namespace": "Testing",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "cabinet", "peer": CABINET, "kind": "Generic", "optional": True}],
    },
)
RACK_ADDED_WITH_A_DIFFERENT_DEFINITION_THAT_THE_DEFAULT_BRANCH_CANNOT_HOLD_REFUSAL = (
    "Both branches added the kind 'TestingRack' with different values. Set the same values on the branch, or rename "
    "the kind on the branch."
)
TAG_RENAMED_TO_THE_NAME_OF_A_KIND_THAT_THE_SCHEMA_HAS_REFUSAL = (
    "Schema operation 0 (node_rename) adds the kind TestingRack, which the schema already has. Make the branch's changes "
    "again on a new branch, which starts with the current schema of the default branch."
)
RACK_ADDED_UNDER_THE_NAME_OF_A_KIND_THAT_THE_SCHEMA_HAS_REFUSAL = (
    "Schema operation 0 (node_add) adds the kind TestingRack, which the schema already has. Make the branch's changes "
    "again on a new branch, which starts with the current schema of the default branch."
)
RACK_ADDED_WITH_DIFFERENT_RELATIONSHIPS_REFUSAL = (
    "Both branches added the kind 'TestingRack' with different values of: relationships. Set the same values on the "
    "branch, or rename the kind on the branch."
)

ADDITION_CASES: list[PlanCase] = [
    PlanCase(
        name="attribute_added_on_both_sides_with_an_equal_definition_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_TEXT]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_TEXT], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            )
        ],
    ),
    PlanCase(
        name="relationship_added_on_both_sides_with_an_equal_definition_is_refused",
        default_branch_changes=[[DEVICE_LABELS]],
        branch_changes=[[DEVICE_LABELS]],
        default_on_branch=[
            StepSummary(operations=[DEVICE_LABELS], operation_positions=[0], refusal=LABELS_ADDED_ON_BOTH_SIDES_REFUSAL)
        ],
        branch_on_default=[
            StepSummary(operations=[DEVICE_LABELS], operation_positions=[0], refusal=LABELS_ADDED_ON_BOTH_SIDES_REFUSAL)
        ],
    ),
    PlanCase(
        name="relationship_that_the_default_branch_also_added_is_added_and_removed_on_the_branch",
        default_branch_changes=[[DEVICE_LABELS]],
        branch_changes=[[DEVICE_LABELS], [REMOVE_DEVICE_LABELS]],
        default_on_branch=[applied(DEVICE_LABELS)],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
        ],
    ),
    PlanCase(
        name="relationship_that_the_branch_also_added_is_added_and_removed_on_the_default_branch",
        default_branch_changes=[[DEVICE_LABELS], [REMOVE_DEVICE_LABELS]],
        branch_changes=[[DEVICE_LABELS]],
        default_on_branch=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
        ],
        branch_on_default=[applied(DEVICE_LABELS)],
    ),
    PlanCase(
        name="kind_added_on_both_sides_with_an_equal_definition",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_RACK]],
        default_on_branch=[left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH)],
        branch_on_default=[left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH)],
    ),
    PlanCase(
        name="kind_with_a_relationship_added_on_both_sides_then_removed_on_the_branch",
        default_branch_changes=[[ADD_RACK_WITH_TAGS]],
        branch_changes=[[ADD_RACK_WITH_TAGS], [REMOVE_RACK]],
        default_on_branch=[applied(ADD_RACK_WITH_TAGS)],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
        ],
        final_kinds=BASE_TESTING_KINDS | {RACK},
        final_relationships={(RACK, "tags"): (TAG, "testingrack__testingtag")},
    ),
    PlanCase(
        name="kind_added_on_both_sides_with_a_different_definition_is_refused_on_its_last_schema_change",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_LABELLED_RACK, LABEL_HEIGHT], [RACK_HEIGHT], [LABEL_WEIGHT]],
        default_on_branch=[
            StepSummary(
                operations=[ADD_RACK],
                operation_positions=[0],
                refusal=RACK_ADDED_WITH_A_DIFFERENT_DEFINITION_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[LABEL_HEIGHT],
                operation_positions=[1],
                left_out=[(0, SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH)],
            ),
            StepSummary(
                operations=[RACK_HEIGHT],
                operation_positions=[0],
                refusal=RACK_ADDED_WITH_A_DIFFERENT_DEFINITION_REFUSAL,
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_with_a_different_definition_is_refused_on_the_schema_change_that_adds_it",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_NUMBER, LABEL_HEIGHT], [LABEL_ASSET_TAG], [LABEL_WEIGHT]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_NUMBER, LABEL_HEIGHT],
                operation_positions=[0, 1],
                refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL,
            ),
            StepSummary(operations=[LABEL_ASSET_TAG], operation_positions=[0], checked=False),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_with_a_different_definition_then_changed_to_the_definition_of_the_other_side_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_NUMBER], [ASSET_TAG_KIND_TEXT]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_NUMBER], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            ),
            StepSummary(operations=[ASSET_TAG_KIND_TEXT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_that_the_default_branch_also_added_is_added_changed_and_removed_on_the_branch",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_NUMBER], [LABEL_ASSET_TAG, LABEL_HEIGHT], [REMOVE_ASSET_TAG]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
            StepSummary(
                operations=[LABEL_HEIGHT],
                operation_positions=[1],
                left_out=[(0, SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH)],
            ),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
        ],
    ),
    PlanCase(
        name="attribute_that_the_branch_also_added_is_added_changed_and_removed_on_the_default_branch",
        default_branch_changes=[[ASSET_TAG_NUMBER], [LABEL_ASSET_TAG, LABEL_HEIGHT], [REMOVE_ASSET_TAG]],
        branch_changes=[[ASSET_TAG_TEXT]],
        default_on_branch=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
            StepSummary(
                operations=[LABEL_HEIGHT],
                operation_positions=[1],
                left_out=[(0, SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH)],
            ),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
        ],
        branch_on_default=[applied(ASSET_TAG_TEXT)],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_default_branch_lacks",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_NUMBER], [LABEL_ASSET_TAG, RENAME_ASSET_TAG_TO_TAG], [DESCRIBE_TAG]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            applied(TAG_NUMBER),
            StepSummary(
                operations=[LABEL_TAG],
                operation_positions=[0],
                left_out=[(1, SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
            ),
            applied(DESCRIBE_TAG),
        ],
        final_attribute_kinds={"asset_tag": "Text", "tag": "Number"},
        final_attribute_texts={"tag": ("Tag", "The tag of the device"), "asset_tag": ("Asset Tag", None)},
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_named_by_a_path_property_and_renamed_on_the_branch",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_TEXT], [IDENTIFY_DEVICES_BY_ASSET_TAG], [RENAME_ASSET_TAG_TO_TAG]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            applied(TAG_TEXT),
            applied(IDENTIFY_DEVICES_BY_TAG),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
        final_attribute_kinds={"asset_tag": "Text", "tag": "Text"},
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_named_twice_by_a_path_property_and_renamed_on_the_branch",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[
            [ASSET_TAG_TEXT],
            [IDENTIFY_DEVICES_BY_ASSET_TAG],
            [IDENTIFY_DEVICES_BY_ASSET_TAG_AND_NAME],
            [RENAME_ASSET_TAG_TO_TAG],
        ],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            applied(TAG_TEXT),
            applied(IDENTIFY_DEVICES_BY_TAG),
            applied(IDENTIFY_DEVICES_BY_TAG_AND_NAME),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
        final_attribute_kinds={"asset_tag": "Text", "tag": "Text"},
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_default_branch_to_a_name_that_the_branch_lacks",
        default_branch_changes=[[ASSET_TAG_NUMBER], [LABEL_ASSET_TAG, RENAME_ASSET_TAG_TO_TAG], [DESCRIBE_TAG]],
        branch_changes=[[ASSET_TAG_TEXT]],
        default_on_branch=[
            applied(TAG_NUMBER),
            StepSummary(
                operations=[LABEL_TAG],
                operation_positions=[0],
                left_out=[(1, SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
            ),
            applied(DESCRIBE_TAG),
        ],
        branch_on_default=[applied(ASSET_TAG_TEXT)],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_default_branch_added",
        default_branch_changes=[[ASSET_TAG_TEXT, TAG_NUMBER_LABELLED_TAG]],
        branch_changes=[[ASSET_TAG_NUMBER_LABELLED_TAG], [RENAME_ASSET_TAG_TO_TAG]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT, TAG_NUMBER_LABELLED_TAG],
                operation_positions=[0, 1],
                refusal=TAG_ADDED_ON_BOTH_SIDES_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_NUMBER_LABELLED_TAG],
                operation_positions=[0],
                refusal=TAG_ADDED_ON_BOTH_SIDES_REFUSAL,
            ),
            StepSummary(operations=[RENAME_ASSET_TAG_TO_TAG], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_on_the_branch_then_renamed_to_a_name_that_the_default_branch_added_is_refused",
        default_branch_changes=[[TAG_NUMBER]],
        branch_changes=[[ASSET_TAG_TEXT], [RENAME_ASSET_TAG_TO_TAG]],
        default_on_branch=[
            StepSummary(operations=[TAG_NUMBER], operation_positions=[0], refusal=TAG_ADDED_ON_BOTH_SIDES_REFUSAL)
        ],
        branch_on_default=[
            applied(ASSET_TAG_TEXT),
            StepSummary(
                operations=[RENAME_ASSET_TAG_TO_TAG], operation_positions=[0], refusal=TAG_ADDED_ON_BOTH_SIDES_REFUSAL
            ),
        ],
    ),
    PlanCase(
        name="attribute_that_both_sides_removed_then_added_again_is_refused",
        default_branch_changes=[[REMOVE_WEIGHT], [WEIGHT_TEXT]],
        branch_changes=[[REMOVE_WEIGHT], [WEIGHT_TEXT]],
        default_on_branch=[
            left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH),
            StepSummary(operations=[WEIGHT_TEXT], operation_positions=[0], refusal=WEIGHT_ADDED_ON_BOTH_SIDES_REFUSAL),
        ],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH),
            StepSummary(operations=[WEIGHT_TEXT], operation_positions=[0], refusal=WEIGHT_ADDED_ON_BOTH_SIDES_REFUSAL),
        ],
    ),
    PlanCase(
        name="attribute_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_attribute_is_refused",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[VENDOR_TEXT]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_MANUFACTURER_TO_VENDOR],
                operation_positions=[0],
                refusal=VENDOR_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[VENDOR_TEXT],
                operation_positions=[0],
                refusal=VENDOR_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="attribute_added_on_the_default_branch_under_the_name_that_the_branch_gave_another_attribute_is_refused",
        default_branch_changes=[[VENDOR_TEXT]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[VENDOR_TEXT],
                operation_positions=[0],
                refusal=VENDOR_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_MANUFACTURER_TO_VENDOR],
                operation_positions=[0],
                refusal=VENDOR_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="attribute_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_attribute_then_removed",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[VENDOR_TEXT], [REMOVE_VENDOR]],
        default_on_branch=[applied(RENAME_MANUFACTURER_TO_VENDOR)],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
        ],
    ),
    PlanCase(
        name="attribute_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_attribute_then_renamed",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[VENDOR_TEXT], [RENAME_VENDOR_TO_SUPPLIER]],
        default_on_branch=[applied(RENAME_MANUFACTURER_TO_VENDOR)],
        branch_on_default=[applied(SUPPLIER_TEXT), left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
    ),
    PlanCase(
        name="attribute_added_on_the_branch_under_the_name_that_the_default_branch_gave_an_attribute_that_the_branch_removed",
        default_branch_changes=[[RENAME_PART_NUMBER_TO_VENDOR]],
        branch_changes=[[REMOVE_PART_NUMBER], [VENDOR_TEXT]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_PART_NUMBER_TO_VENDOR],
                operation_positions=[0],
                refusal=PART_NUMBER_REMOVED_ON_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[applied(REMOVE_VENDOR), applied(VENDOR_TEXT)],
    ),
    PlanCase(
        name="relationship_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_relationship_is_refused",
        default_branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        branch_changes=[[DEVICE_LABELS]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_SPARE_SFPS_TO_LABELS],
                operation_positions=[0],
                refusal=LABELS_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[DEVICE_LABELS],
                operation_positions=[0],
                refusal=LABELS_ADDED_ON_THE_BRANCH_AND_GIVEN_BY_A_RENAME_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="relationship_added_on_the_default_branch_under_the_name_that_the_branch_gave_another_relationship_is_refused",
        default_branch_changes=[[DEVICE_LABELS]],
        branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        default_on_branch=[
            StepSummary(
                operations=[DEVICE_LABELS],
                operation_positions=[0],
                refusal=LABELS_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_SPARE_SFPS_TO_LABELS],
                operation_positions=[0],
                refusal=LABELS_GIVEN_BY_A_RENAME_ON_THE_BRANCH_AND_ADDED_ON_THE_DEFAULT_BRANCH_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="relationship_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_relationship_then_removed",
        default_branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        branch_changes=[[DEVICE_LABELS], [REMOVE_DEVICE_LABELS]],
        default_on_branch=[applied(RENAME_SPARE_SFPS_TO_LABELS)],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH),
        ],
    ),
    PlanCase(
        name="relationship_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_relationship_then_renamed",
        default_branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        branch_changes=[[DEVICE_LABELS], [RENAME_LABELS_TO_MARKS]],
        default_on_branch=[applied(RENAME_SPARE_SFPS_TO_LABELS)],
        branch_on_default=[applied(DEVICE_MARKS), left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
    ),
    PlanCase(
        name="relationship_added_on_the_default_branch_under_the_name_that_the_branch_gave_another_relationship_then_removed",
        default_branch_changes=[[DEVICE_LABELS], [REMOVE_DEVICE_LABELS]],
        branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        default_on_branch=[
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
            left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_DEFAULT_BRANCH),
        ],
        branch_on_default=[applied(RENAME_SPARE_SFPS_TO_LABELS)],
    ),
    PlanCase(
        name="relationship_added_on_the_default_branch_under_the_name_that_the_branch_gave_another_relationship_then_renamed",
        default_branch_changes=[[DEVICE_LABELS], [RENAME_LABELS_TO_MARKS]],
        branch_changes=[[RENAME_SPARE_SFPS_TO_LABELS]],
        default_on_branch=[applied(DEVICE_MARKS), left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
        branch_on_default=[applied(RENAME_SPARE_SFPS_TO_LABELS)],
    ),
    PlanCase(
        name="kind_added_on_the_branch_under_the_name_that_the_default_branch_gave_another_kind_is_refused",
        default_branch_changes=[[RENAME_TAG_TO_RACK]],
        branch_changes=[[ADD_RACK_WITH_SFPS]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_TAG_TO_RACK],
                operation_positions=[0],
                refusal=TAG_RENAMED_TO_THE_NAME_OF_A_KIND_THAT_THE_SCHEMA_HAS_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ADD_RACK_WITH_SFPS],
                operation_positions=[0],
                refusal=RACK_ADDED_UNDER_THE_NAME_OF_A_KIND_THAT_THE_SCHEMA_HAS_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="kind_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_default_branch_lacks",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_RACK], [RENAME_RACK_TO_CABINET]],
        default_on_branch=[applied(ADD_RACK)],
        branch_on_default=[applied(ADD_CABINET), left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION)],
    ),
    PlanCase(
        name="kind_with_a_relationship_added_on_both_sides_then_renamed_on_the_branch_keeps_the_identifier_of_the_relationship",
        default_branch_changes=[[ADD_RACK_WITH_TAGS]],
        branch_changes=[[ADD_RACK_WITH_TAGS], [RENAME_RACK_TO_CABINET]],
        default_on_branch=[applied(ADD_RACK_WITH_TAGS)],
        branch_on_default=[
            applied(ADD_CABINET_WITH_THE_TAGS_OF_THE_RACK),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
    ),
    PlanCase(
        name="kind_with_a_relationship_added_on_both_sides_then_renamed_on_the_branch_to_a_kind_that_the_default_branch_added_with_an_equal_definition",
        default_branch_changes=[[ADD_LABELLED_RACK_WITH_TAGS, ADD_LABELLED_CABINET_WITH_THE_TAGS_OF_THE_RACK]],
        branch_changes=[[ADD_LABELLED_RACK_WITH_TAGS], [RENAME_RACK_TO_CABINET]],
        default_on_branch=[
            StepSummary(
                operations=[ADD_LABELLED_RACK_WITH_TAGS],
                operation_positions=[0],
                left_out=[(1, SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH)],
            )
        ],
        branch_on_default=[
            left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH),
            left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH),
        ],
        final_kinds=BASE_TESTING_KINDS | {RACK, CABINET},
        final_relationships={
            (RACK, "tags"): (TAG, "testingrack__testingtag"),
            (CABINET, "tags"): (TAG, "testingrack__testingtag"),
        },
    ),
    PlanCase(
        name="kind_with_a_relationship_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_branch_freed_before_adding_it",
        default_branch_changes=[[ADD_RACK_WITH_SFPS]],
        branch_changes=[[RENAME_TAG_TO_MARKER, ADD_RACK_WITH_SFPS], [RENAME_RACK_TO_TAG]],
        default_on_branch=[applied(ADD_RACK_WITH_SFPS)],
        branch_on_default=[
            applied(RENAME_TAG_TO_MARKER, ADD_TAG_WITH_THE_SFPS_OF_THE_RACK),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
        final_kinds=BASE_TESTING_KINDS | {RACK, MARKER},
        final_attributes={(MARKER, "description"): "Text", (TAG, "description"): None},
        final_relationships={
            (RACK, "sfps"): (SFP, "testingrack__testingsfp"),
            (TAG, "sfps"): (SFP, "testingrack__testingsfp"),
        },
    ),
    PlanCase(
        name="attribute_of_a_kind_added_in_the_same_schema_change_on_both_sides_then_renamed_on_the_branch_follows_the_kind",
        default_branch_changes=[[ADD_RACK_WITH_TAGS]],
        branch_changes=[[ADD_RACK_WITH_TAGS, RACK_HEIGHT], [RENAME_RACK_TO_CABINET]],
        default_on_branch=[applied(ADD_RACK_WITH_TAGS)],
        branch_on_default=[
            applied(ADD_CABINET_WITH_THE_TAGS_OF_THE_RACK, CABINET_HEIGHT),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
        final_kinds=BASE_TESTING_KINDS | {RACK, CABINET},
        final_attributes={(CABINET, "height"): "Number", (RACK, "height"): None},
        final_relationships={
            (RACK, "tags"): (TAG, "testingrack__testingtag"),
            (CABINET, "tags"): (TAG, "testingrack__testingtag"),
        },
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_branch_freed_after_adding_it_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_TEXT], [RENAME_WEIGHT_TO_MASS], [RENAME_ASSET_TAG_TO_WEIGHT]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_TEXT],
                operation_positions=[0],
                refusal=ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_WEIGHT_REFUSAL,
            ),
            StepSummary(operations=[RENAME_WEIGHT_TO_MASS], operation_positions=[0], checked=False),
            StepSummary(operations=[RENAME_ASSET_TAG_TO_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_default_branch_to_a_name_that_it_freed_after_adding_it_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT], [RENAME_WEIGHT_TO_MASS], [RENAME_ASSET_TAG_TO_WEIGHT]],
        branch_changes=[[ASSET_TAG_TEXT]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT],
                operation_positions=[0],
                refusal=ASSET_TAG_RENAMED_ON_THE_DEFAULT_BRANCH_TO_THE_NAME_OF_WEIGHT_REFUSAL,
            ),
            StepSummary(operations=[RENAME_WEIGHT_TO_MASS], operation_positions=[0], checked=False),
            StepSummary(operations=[RENAME_ASSET_TAG_TO_WEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(ASSET_TAG_TEXT)],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_branch_freed_before_adding_it",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[RENAME_WEIGHT_TO_MASS, ASSET_TAG_TEXT], [RENAME_ASSET_TAG_TO_WEIGHT]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            applied(RENAME_WEIGHT_TO_MASS, WEIGHT_TEXT),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_of_a_kind_that_the_default_branch_renamed_then_renamed_on_the_branch_to_a_name_that_the_branch_freed_after_adding_it_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT], [RENAME_DEVICE_TO_EQUIPMENT]],
        branch_changes=[[ASSET_TAG_TEXT], [RENAME_WEIGHT_TO_MASS], [RENAME_ASSET_TAG_TO_WEIGHT]],
        default_on_branch=[applied(ASSET_TAG_TEXT), applied(RENAME_DEVICE_TO_EQUIPMENT)],
        branch_on_default=[
            StepSummary(
                operations=[EQUIPMENT_ASSET_TAG_TEXT],
                operation_positions=[0],
                refusal=ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_WEIGHT_OF_A_RENAMED_KIND_REFUSAL,
            ),
            StepSummary(operations=[RENAME_EQUIPMENT_WEIGHT_TO_MASS], operation_positions=[0], checked=False),
            StepSummary(operations=[RENAME_EQUIPMENT_ASSET_TAG_TO_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_the_name_that_the_default_branch_gave_an_attribute_that_the_branch_removed_after_adding_it_is_refused",
        default_branch_changes=[[ASSET_TAG_TEXT, RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[ASSET_TAG_TEXT], [REMOVE_MANUFACTURER], [RENAME_ASSET_TAG_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[ASSET_TAG_TEXT, RENAME_MANUFACTURER_TO_VENDOR],
                operation_positions=[0, 1],
                refusal=MANUFACTURER_REMOVED_ON_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ASSET_TAG_TEXT],
                operation_positions=[0],
                refusal=ASSET_TAG_RENAMED_ON_THE_BRANCH_TO_THE_NAME_THAT_THE_DEFAULT_BRANCH_GAVE_MANUFACTURER_REFUSAL,
            ),
            StepSummary(operations=[REMOVE_VENDOR], operation_positions=[0], checked=False),
            StepSummary(operations=[RENAME_ASSET_TAG_TO_VENDOR], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_branch_removed_before_adding_it",
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[REMOVE_WEIGHT], [ASSET_TAG_TEXT], [RENAME_ASSET_TAG_TO_WEIGHT]],
        default_on_branch=[applied(ASSET_TAG_TEXT)],
        branch_on_default=[
            applied(REMOVE_WEIGHT),
            applied(WEIGHT_TEXT),
            left_out(SchemaChangeLeftOutReason.INCLUDED_IN_ADDITION),
        ],
    ),
    PlanCase(
        name="kind_added_on_both_sides_then_renamed_on_the_branch_to_a_name_that_the_branch_freed_after_adding_it_is_refused",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_RACK], [RENAME_TAG_TO_MARKER], [RENAME_RACK_TO_TAG]],
        default_on_branch=[applied(ADD_RACK)],
        branch_on_default=[
            StepSummary(
                operations=[ADD_RACK],
                operation_positions=[0],
                refusal=RACK_RENAMED_ON_THE_BRANCH_TO_THE_NAME_OF_TAG_REFUSAL,
            ),
            StepSummary(operations=[RENAME_TAG_TO_MARKER], operation_positions=[0], checked=False),
            StepSummary(operations=[RENAME_RACK_TO_TAG], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="kind_added_on_both_sides_with_a_definition_that_the_other_side_cannot_hold_is_refused",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[ADD_CABINET, ADD_RACK_IN_A_CABINET]],
        default_on_branch=[
            StepSummary(
                operations=[ADD_RACK], operation_positions=[0], refusal=RACK_ADDED_WITH_DIFFERENT_RELATIONSHIPS_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[ADD_CABINET, ADD_RACK_IN_A_CABINET],
                operation_positions=[0, 1],
                refusal=RACK_ADDED_WITH_A_DIFFERENT_DEFINITION_THAT_THE_DEFAULT_BRANCH_CANNOT_HOLD_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="attribute_that_the_default_branch_also_added_is_added_on_the_branch_to_a_kind_that_the_branch_removes",
        default_branch_changes=[[TAG_SUMMARY_TEXT]],
        branch_changes=[[TAG_SUMMARY_NUMBER], [REMOVE_TAG]],
        default_on_branch=[
            StepSummary(operations=[TAG_SUMMARY_TEXT], operation_positions=[0], refusal=TAG_REMOVED_ON_BRANCH_REFUSAL)
        ],
        branch_on_default=[left_out(SchemaChangeLeftOutReason.ADDED_AND_REMOVED_ON_BRANCH), applied(REMOVE_TAG)],
    ),
    PlanCase(
        name="attribute_that_both_sides_have_had_from_the_start_removed_then_added_on_the_branch",
        default_branch_changes=[],
        branch_changes=[[REMOVE_WEIGHT], [WEIGHT_TEXT]],
        default_on_branch=[],
        branch_on_default=[applied(REMOVE_WEIGHT), applied(WEIGHT_TEXT)],
        final_attribute_kinds={"weight": "Text"},
    ),
    PlanCase(
        name="attribute_that_both_sides_have_had_from_the_start_removed_then_added_on_the_default_branch",
        default_branch_changes=[[REMOVE_WEIGHT], [WEIGHT_TEXT]],
        branch_changes=[],
        default_on_branch=[applied(REMOVE_WEIGHT), applied(WEIGHT_TEXT)],
        branch_on_default=[],
    ),
    PlanCase(
        name="attribute_that_both_sides_have_had_from_the_start_renamed_on_the_branch_before_its_name_is_added",
        default_branch_changes=[],
        branch_changes=[[RENAME_WEIGHT_TO_MASS], [WEIGHT_TEXT]],
        default_on_branch=[],
        branch_on_default=[applied(RENAME_WEIGHT_TO_MASS), applied(WEIGHT_TEXT)],
        final_attribute_kinds={"mass": "Number", "weight": "Text"},
    ),
    PlanCase(
        name="attribute_that_both_sides_have_had_from_the_start_renamed_on_the_default_branch_before_its_name_is_added",
        default_branch_changes=[[RENAME_WEIGHT_TO_MASS], [WEIGHT_TEXT]],
        branch_changes=[],
        default_on_branch=[applied(RENAME_WEIGHT_TO_MASS), applied(WEIGHT_TEXT)],
        branch_on_default=[],
    ),
]

RENAME_MANUFACTURER_TO_MAKER = rename_device_attribute("manufacturer", "maker")
RENAME_MAKER_TO_VENDOR = rename_device_attribute("maker", "vendor")
RENAME_TAG_TO_LABEL = rename_kind(kind=TAG, namespace="Testing", name="Label")
RENAME_LABEL_TO_MARKER = rename_kind(kind=LABEL, namespace="Testing", name="Marker")

MANUFACTURER_RENAMED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches renamed the attribute 'manufacturer' of 'TestingDevice': the branch to 'maker', the default "
    "branch to 'vendor'. Make the branch's changes again on a new branch without the rename."
)
TAG_RENAMED_ON_BOTH_SIDES_REFUSAL = (
    "Both branches renamed the kind 'TestingTag': the branch to 'TestingLabel', the default branch to "
    "'TestingMarker'. Make the branch's changes again on a new branch without the rename."
)
MANUFACTURER_RENAMED_TO_ONE_NAME_REFUSAL = (
    "Both branches renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor'. Make the branch's changes "
    "again on a new branch without the rename."
)
RENAME_VENDOR_TO_VENDOR = rename_device_attribute("vendor", "vendor")
TAG_RENAMED_TO_ONE_NAME_REFUSAL = (
    "Both branches renamed the kind 'TestingTag' to 'TestingMarker'. Make the branch's changes again on a new branch "
    "without the rename."
)
INTERFACE_HOLDER_RENAMED_TO_ONE_NAME_REFUSAL = (
    "Both branches renamed the kind 'TestingInterfaceHolder' to 'TestingChassis'. Make the branch's changes again on "
    "a new branch without the rename."
)
RENAME_MARKER_TO_MARKER = rename_kind(kind=MARKER, namespace="Testing", name="Marker")
RENAME_SPARE_SFPS_TO_SPARES = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", new_name="spares")
RENAME_SPARES_TO_SPARES = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="spares", new_name="spares")
SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL = (
    "Both branches renamed the relationship 'spare_sfps' of 'TestingDevice' to 'spares'. Make the branch's changes "
    "again on a new branch without the rename."
)
MANUFACTURER_AND_PART_NUMBER_RENAMED_TO_ONE_NAME_REFUSAL = (
    "The branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the default branch renamed "
    "the attribute 'part_number' of 'TestingDevice' to 'vendor'. Make the branch's changes again on a new branch "
    "without the rename."
)

RENAME_CASES: list[PlanCase] = [
    PlanCase(
        name="attribute_renamed_on_both_sides_to_different_names_is_refused_on_the_first_rename_of_each_side",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[LABEL_HEIGHT], [RENAME_MANUFACTURER_TO_MAKER], [LABEL_WEIGHT]],
        default_on_branch=[
            StepSummary(
                operations=[rename_device_attribute("maker", "vendor")],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_ON_BOTH_SIDES_REFUSAL,
            )
        ],
        branch_on_default=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[rename_device_attribute("vendor", "maker")],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_ON_BOTH_SIDES_REFUSAL,
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="kind_renamed_on_both_sides_to_different_names_is_refused_on_the_first_rename_of_each_side",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[LABEL_HEIGHT], [RENAME_TAG_TO_LABEL], [LABEL_WEIGHT]],
        default_on_branch=[
            StepSummary(
                operations=[rename_kind(kind=LABEL, namespace="Testing", name="Marker")],
                operation_positions=[0],
                refusal=TAG_RENAMED_ON_BOTH_SIDES_REFUSAL,
            )
        ],
        branch_on_default=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[rename_kind(kind=MARKER, namespace="Testing", name="Label")],
                operation_positions=[0],
                refusal=TAG_RENAMED_ON_BOTH_SIDES_REFUSAL,
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_renamed_on_the_branch_then_renamed_to_the_name_of_the_default_branch_is_refused",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_MAKER], [RENAME_MAKER_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_VENDOR_TO_VENDOR],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[rename_device_attribute("vendor", "maker")],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_TO_ONE_NAME_REFUSAL,
            ),
            StepSummary(operations=[RENAME_VENDOR_TO_VENDOR], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_renamed_on_the_default_branch_then_renamed_to_the_name_of_the_branch_is_refused",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_MAKER], [RENAME_MAKER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[rename_device_attribute("vendor", "maker")],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_TO_ONE_NAME_REFUSAL,
            ),
            StepSummary(operations=[RENAME_VENDOR_TO_VENDOR], operation_positions=[0], checked=False),
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_VENDOR_TO_VENDOR],
                operation_positions=[0],
                refusal=MANUFACTURER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="relationship_renamed_on_both_sides_to_one_name_is_refused",
        default_branch_changes=[[RENAME_SPARE_SFPS_TO_SPARES]],
        branch_changes=[[RENAME_SPARE_SFPS_TO_SPARES]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_SPARES_TO_SPARES],
                operation_positions=[0],
                refusal=SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_SPARES_TO_SPARES],
                operation_positions=[0],
                refusal=SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="two_attributes_that_each_side_renamed_to_one_name_are_refused",
        default_branch_changes=[[RENAME_PART_NUMBER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_PART_NUMBER_TO_VENDOR],
                operation_positions=[0],
                refusal=MANUFACTURER_AND_PART_NUMBER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_MANUFACTURER_TO_VENDOR],
                operation_positions=[0],
                refusal=MANUFACTURER_AND_PART_NUMBER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="attribute_renamed_on_the_branch_to_the_name_that_the_default_branch_gave_another_attribute_stays_refused_once_renamed_again",
        default_branch_changes=[[RENAME_PART_NUMBER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR], [RENAME_VENDOR_TO_SUPPLIER]],
        default_on_branch=[applied(RENAME_PART_NUMBER_TO_VENDOR)],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_MANUFACTURER_TO_VENDOR],
                operation_positions=[0],
                refusal=MANUFACTURER_AND_PART_NUMBER_RENAMED_TO_ONE_NAME_REFUSAL,
            ),
            StepSummary(operations=[RENAME_VENDOR_TO_SUPPLIER], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="attribute_renamed_on_the_branch_to_the_name_that_the_default_branch_gave_an_attribute_that_the_branch_removed",
        default_branch_changes=[[RENAME_PART_NUMBER_TO_VENDOR]],
        branch_changes=[[REMOVE_PART_NUMBER], [RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_PART_NUMBER_TO_VENDOR],
                operation_positions=[0],
                refusal=PART_NUMBER_REMOVED_ON_BRANCH_REFUSAL,
            )
        ],
        branch_on_default=[applied(REMOVE_VENDOR), applied(RENAME_MANUFACTURER_TO_VENDOR)],
    ),
    PlanCase(
        name="kind_renamed_on_both_sides_to_the_same_name_is_refused",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[RENAME_TAG_TO_MARKER]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL
            )
        ],
    ),
    PlanCase(
        name="kind_renamed_on_the_branch_then_renamed_to_the_name_of_the_default_branch_is_refused",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[RENAME_TAG_TO_LABEL], [RENAME_LABEL_TO_MARKER]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[rename_kind(kind=MARKER, namespace="Testing", name="Label")],
                operation_positions=[0],
                refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL,
            ),
            StepSummary(operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="kind_renamed_on_the_default_branch_then_renamed_to_the_name_of_the_branch_is_refused",
        default_branch_changes=[[RENAME_TAG_TO_LABEL], [RENAME_LABEL_TO_MARKER]],
        branch_changes=[[RENAME_TAG_TO_MARKER]],
        default_on_branch=[
            StepSummary(
                operations=[rename_kind(kind=MARKER, namespace="Testing", name="Label")],
                operation_positions=[0],
                refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL,
            ),
            StepSummary(operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], checked=False),
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_MARKER_TO_MARKER], operation_positions=[0], refusal=TAG_RENAMED_TO_ONE_NAME_REFUSAL
            )
        ],
    ),
]

LABEL_MANUFACTURER = set_device_attribute("manufacturer", "label", "Maker")
RENAME_TAG_DESCRIPTION_TO_SUMMARY = rename_element(kind=TAG, section=ATTRIBUTES, name="description", new_name="summary")

MOVED_NAME_CASES: list[PlanCase] = [
    PlanCase(
        name="property_of_an_attribute_that_the_default_branch_renamed",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[LABEL_MANUFACTURER]],
        default_on_branch=[applied(RENAME_MANUFACTURER_TO_VENDOR)],
        branch_on_default=[applied(set_device_attribute("vendor", "label", "Maker"))],
    ),
    PlanCase(
        name="property_of_an_attribute_that_the_branch_renamed",
        default_branch_changes=[[LABEL_MANUFACTURER]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[applied(set_device_attribute("vendor", "label", "Maker"))],
        branch_on_default=[applied(RENAME_MANUFACTURER_TO_VENDOR)],
    ),
    PlanCase(
        name="attribute_that_the_default_branch_renamed_on_a_kind_that_the_branch_renamed_is_refused",
        default_branch_changes=[[RENAME_TAG_DESCRIPTION_TO_SUMMARY]],
        branch_changes=[
            [RENAME_TAG_TO_LABEL],
            [
                set_element_property(
                    kind=LABEL, section=ATTRIBUTES, name="description", property_name="label", value="Summary"
                )
            ],
        ],
        default_on_branch=[
            StepSummary(
                operations=[rename_element(kind=LABEL, section=ATTRIBUTES, name="description", new_name="summary")],
                operation_positions=[0],
                refusal=(
                    "The default branch renamed the attribute 'description' of 'TestingTag' to 'summary', and the "
                    "branch renamed the kind 'TestingTag' to 'TestingLabel'. Make the branch's changes again on a new "
                    "branch without the rename."
                ),
            )
        ],
        branch_on_default=[
            applied(RENAME_TAG_TO_LABEL),
            applied(
                set_element_property(
                    kind=LABEL, section=ATTRIBUTES, name="summary", property_name="label", value="Summary"
                )
            ),
        ],
    ),
    PlanCase(
        name="attribute_that_the_branch_renamed_on_a_kind_that_the_default_branch_renamed_is_refused",
        default_branch_changes=[
            [RENAME_TAG_TO_LABEL],
            [
                set_element_property(
                    kind=LABEL, section=ATTRIBUTES, name="description", property_name="label", value="Summary"
                )
            ],
        ],
        branch_changes=[[RENAME_TAG_DESCRIPTION_TO_SUMMARY]],
        default_on_branch=[
            applied(RENAME_TAG_TO_LABEL),
            applied(
                set_element_property(
                    kind=LABEL, section=ATTRIBUTES, name="summary", property_name="label", value="Summary"
                )
            ),
        ],
        branch_on_default=[
            StepSummary(
                operations=[rename_element(kind=LABEL, section=ATTRIBUTES, name="description", new_name="summary")],
                operation_positions=[0],
                refusal=(
                    "The branch renamed the attribute 'description' of 'TestingTag' to 'summary', and the default "
                    "branch renamed the kind 'TestingTag' to 'TestingLabel'. Make the branch's changes again on a new "
                    "branch without the rename."
                ),
            )
        ],
    ),
]

DEFAULT_BRANCH_LABEL = set_device_attribute("manufacturer", "label", "Vendor")
BRANCH_LABEL = set_device_attribute("manufacturer", "label", "Maker")
MANUFACTURER_LABEL_CONFLICT_REFUSAL = (
    "The conflict on the property 'label' of the attribute 'manufacturer' of 'TestingDevice' is not resolved. "
    "Select the branch to keep for this conflict in a proposed change, and merge the proposed change."
)


def manufacturer_label_conflict(selected: ConflictSide | None) -> SchemaPropertyResolution:
    return SchemaPropertyResolution(
        element=attribute_key(DEVICE, "manufacturer"), property_name="label", selected=selected
    )


CONFLICT_CASES: list[PlanCase] = [
    PlanCase(
        name="conflict_resolved_for_the_default_branch",
        default_branch_changes=[[DEFAULT_BRANCH_LABEL]],
        branch_changes=[[BRANCH_LABEL]],
        resolutions=(manufacturer_label_conflict(ConflictSide.DEFAULT_BRANCH),),
        default_on_branch=[applied(DEFAULT_BRANCH_LABEL)],
        branch_on_default=[left_out(SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_DEFAULT_BRANCH)],
    ),
    PlanCase(
        name="conflict_resolved_for_the_branch",
        default_branch_changes=[[DEFAULT_BRANCH_LABEL]],
        branch_changes=[[BRANCH_LABEL]],
        resolutions=(manufacturer_label_conflict(ConflictSide.BRANCH),),
        default_on_branch=[left_out(SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH)],
        branch_on_default=[applied(BRANCH_LABEL)],
    ),
    PlanCase(
        name="conflict_on_the_property_that_holds_the_property_of_each_operation",
        default_branch_changes=[[set_device_attribute("manufacturer", "parameters.max_length", 40)]],
        branch_changes=[[set_device_attribute("manufacturer", "parameters.max_length", 60)]],
        resolutions=(
            SchemaPropertyResolution(
                element=attribute_key(DEVICE, "manufacturer"), property_name="parameters", selected=ConflictSide.BRANCH
            ),
        ),
        default_on_branch=[left_out(SchemaChangeLeftOutReason.CONFLICT_RESOLVED_FOR_BRANCH)],
        branch_on_default=[applied(set_device_attribute("manufacturer", "parameters.max_length", 60))],
    ),
    PlanCase(
        name="conflict_that_is_not_resolved",
        default_branch_changes=[[DEFAULT_BRANCH_LABEL], [LABEL_HEIGHT]],
        branch_changes=[[BRANCH_LABEL], [LABEL_WEIGHT]],
        resolutions=(manufacturer_label_conflict(None),),
        default_on_branch=[
            StepSummary(
                operations=[DEFAULT_BRANCH_LABEL],
                operation_positions=[0],
                refusal=MANUFACTURER_LABEL_CONFLICT_REFUSAL,
            ),
            StepSummary(operations=[LABEL_HEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[
            StepSummary(
                operations=[BRANCH_LABEL], operation_positions=[0], refusal=MANUFACTURER_LABEL_CONFLICT_REFUSAL
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="conflict_on_a_property_that_no_operation_names",
        default_branch_changes=[[DEFAULT_BRANCH_LABEL]],
        branch_changes=[[LABEL_HEIGHT]],
        resolutions=(
            SchemaPropertyResolution(element=kind_key(INTERFACE), property_name="used_by", selected=None),
            SchemaPropertyResolution(
                element=attribute_key(DEVICE, "manufacturer"), property_name="description", selected=None
            ),
        ),
        default_on_branch=[applied(DEFAULT_BRANCH_LABEL)],
        branch_on_default=[applied(LABEL_HEIGHT)],
    ),
]

COUNTER = add_element(
    kind=TAG,
    section=ATTRIBUTES,
    definition={
        "name": "counter",
        "kind": "NumberPool",
        "read_only": True,
        "parameters": {"start_range": 1, "end_range": 100},
    },
)

INTERFACE_COUNTER = COUNTER.model_copy(update={"kind": INTERFACE})
INTERFACE_HOLDER_COUNTER = COUNTER.model_copy(update={"kind": INTERFACE_HOLDER})
RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT = [
    rename_kind(kind=PHYSICAL_INTERFACE, namespace="Testing", name="PhysicalPort"),
    set_element_property(kind=SFP, section=RELATIONSHIPS, name="interface", property_name="peer", value=PHYSICAL_PORT),
]

NUMBER_POOL_CASES: list[PlanCase] = [
    PlanCase(
        name="number_pool_attribute_added_on_the_branch_to_a_kind_that_the_default_branch_renamed",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[LABEL_HEIGHT], [COUNTER], [LABEL_WEIGHT]],
        default_on_branch=[applied(RENAME_TAG_TO_MARKER)],
        branch_on_default=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[COUNTER.model_copy(update={"kind": MARKER})],
                operation_positions=[0],
                refusal=(
                    "The branch added the NumberPool attribute 'counter' to the kind 'TestingTag', which the default "
                    "branch renamed to 'TestingMarker'. Make the branch's changes again on a new branch created after "
                    "the rename."
                ),
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_default_branch_to_a_kind_that_the_branch_renamed",
        default_branch_changes=[[LABEL_HEIGHT], [COUNTER], [LABEL_WEIGHT]],
        branch_changes=[[RENAME_TAG_TO_LABEL]],
        default_on_branch=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[COUNTER.model_copy(update={"kind": LABEL})],
                operation_positions=[0],
                refusal=(
                    "The default branch added the NumberPool attribute 'counter' to the kind 'TestingTag', which the "
                    "branch renamed to 'TestingLabel'. Make the branch's changes again on a new branch without the "
                    "rename."
                ),
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(RENAME_TAG_TO_LABEL)],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_branch_to_a_kind_that_no_side_renamed",
        default_branch_changes=[[LABEL_TAG_DESCRIPTION]],
        branch_changes=[[COUNTER]],
        default_on_branch=[applied(LABEL_TAG_DESCRIPTION)],
        branch_on_default=[applied(COUNTER)],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_default_branch_to_a_kind_that_no_side_renamed",
        default_branch_changes=[[COUNTER]],
        branch_changes=[[LABEL_TAG_DESCRIPTION]],
        default_on_branch=[applied(COUNTER)],
        branch_on_default=[applied(LABEL_TAG_DESCRIPTION)],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_branch_to_a_generic_whose_inheriting_kind_the_default_branch_renamed",
        default_branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        branch_changes=[[LABEL_HEIGHT], [INTERFACE_COUNTER], [LABEL_WEIGHT]],
        default_on_branch=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
        branch_on_default=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[INTERFACE_COUNTER],
                operation_positions=[0],
                refusal=(
                    "The branch added the NumberPool attribute 'counter' to the generic 'TestingInterface', and the "
                    "default branch renamed the kind 'TestingPhysicalInterface', which inherits from it, to "
                    "'TestingPhysicalPort'. Make the branch's changes again on a new branch created after the rename."
                ),
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_default_branch_to_a_generic_whose_inheriting_kind_the_branch_renamed",
        default_branch_changes=[[LABEL_HEIGHT], [INTERFACE_COUNTER], [LABEL_WEIGHT]],
        branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        default_on_branch=[
            applied(LABEL_HEIGHT),
            StepSummary(
                operations=[INTERFACE_COUNTER],
                operation_positions=[0],
                refusal=(
                    "The default branch added the NumberPool attribute 'counter' to the generic 'TestingInterface', and "
                    "the branch renamed the kind 'TestingPhysicalInterface', which inherits from it, to "
                    "'TestingPhysicalPort'. Make the branch's changes again on a new branch without the rename."
                ),
            ),
            StepSummary(operations=[LABEL_WEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
    ),
    PlanCase(
        name="number_pool_attribute_added_on_the_branch_to_a_generic_that_no_renamed_kind_inherits",
        default_branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        branch_changes=[[INTERFACE_HOLDER_COUNTER]],
        default_on_branch=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
        branch_on_default=[applied(INTERFACE_HOLDER_COUNTER)],
    ),
]

RENAME_SFP_TO_OPTIC = rename_element(kind=PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp", new_name="optic")
RENAME_INTERFACE_ENABLED_TO_ACTIVE = rename_element(
    kind=INTERFACE, section=ATTRIBUTES, name="enabled", new_name="active"
)
FIELD_OF_RENAMED_KIND_CASES: list[PlanCase] = [
    PlanCase(
        name="relationship_that_the_default_branch_renamed_on_a_kind_that_the_branch_renamed_is_refused",
        default_branch_changes=[[RENAME_SFP_TO_OPTIC]],
        branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        default_on_branch=[
            StepSummary(
                operations=[rename_element(kind=PHYSICAL_PORT, section=RELATIONSHIPS, name="sfp", new_name="optic")],
                operation_positions=[0],
                refusal=(
                    "The default branch renamed the relationship 'sfp' of 'TestingPhysicalInterface' to 'optic', and "
                    "the branch renamed the kind 'TestingPhysicalInterface' to 'TestingPhysicalPort'. Make the "
                    "branch's changes again on a new branch without the rename."
                ),
            )
        ],
        branch_on_default=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
    ),
    PlanCase(
        name="attribute_that_the_branch_renamed_on_a_generic_whose_inheriting_kind_the_default_branch_renamed_is_refused",
        default_branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        branch_changes=[[RENAME_INTERFACE_ENABLED_TO_ACTIVE]],
        default_on_branch=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_INTERFACE_ENABLED_TO_ACTIVE],
                operation_positions=[0],
                refusal=(
                    "The branch renamed the attribute 'enabled' of 'TestingInterface' to 'active', and the default "
                    "branch renamed the kind 'TestingPhysicalInterface', which inherits from 'TestingInterface', to "
                    "'TestingPhysicalPort'. Make the branch's changes again on a new branch without the rename."
                ),
            )
        ],
    ),
    PlanCase(
        name="attribute_that_the_branch_renamed_on_a_kind_that_no_side_renamed_beside_a_kind_that_the_default_branch_renamed",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        default_on_branch=[applied(RENAME_TAG_TO_MARKER)],
        branch_on_default=[applied(RENAME_MANUFACTURER_TO_VENDOR)],
    ),
]


def device_tags(peer: str) -> SchemaOperation:
    return add_element(
        kind=DEVICE,
        section=RELATIONSHIPS,
        definition={"name": "tags", "peer": peer, "kind": "Generic", "cardinality": "many", "optional": True},
    )


def shelf(generic: str) -> SchemaOperation:
    return add_kind(
        kind=SHELF,
        definition={
            "name": "Shelf",
            "namespace": "Testing",
            "inherit_from": [generic],
            "attributes": [{"name": "name", "kind": "Text"}],
        },
    )


def tag_inherits(generic: str) -> SchemaOperation:
    return set_kind_property(kind=TAG, property_name="inherit_from", value=[generic])


MOVE_DEVICE_TAGS_TO_SFP = set_element_property(
    kind=DEVICE, section=RELATIONSHIPS, name="tags", property_name="peer", value=SFP
)


def move_spare_sfps(peer: str) -> SchemaOperation:
    return set_element_property(kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", property_name="peer", value=peer)


RENAME_INTERFACE_HOLDER_TO_CHASSIS = [
    rename_kind(kind=INTERFACE_HOLDER, namespace="Testing", name="Chassis"),
    set_kind_property(kind=DEVICE, property_name="inherit_from", value=[CHASSIS]),
    set_element_property(kind=INTERFACE, section=RELATIONSHIPS, name="device", property_name="peer", value=CHASSIS),
]
RENAME_CHASSIS_TO_CHASSIS = rename_kind(kind=CHASSIS, namespace="Testing", name="Chassis")
ADD_LAG_INTERFACE = add_kind(
    kind=LAG_INTERFACE, definition={"name": "LagInterface", "namespace": "Testing", "inherit_from": [INTERFACE]}
)
ADD_PLUGGABLE = add_kind(
    kind=PLUGGABLE,
    node_type=SchemaOperationNodeType.GENERIC,
    definition={
        "name": "Pluggable",
        "namespace": "Testing",
        "attributes": [{"name": "slot", "kind": "Text", "optional": True}],
    },
)

DEVICE_TAGS_NAME_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL = (
    "The relationship 'tags' of 'TestingDevice' refers to the kind 'TestingTag', which the default branch renamed to "
    "'TestingMarker'. Remove the relationship on the branch, or make the branch's changes again on a new branch created "
    "after the rename."
)
DEVICE_TAGS_NAME_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL = (
    "The relationship 'tags' of 'TestingDevice' refers to the kind 'TestingTag', which the branch renamed to "
    "'TestingLabel'. Make the branch's changes again on a new branch without the rename."
)
SHELF_NAMES_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL = (
    "The kind 'TestingShelf' refers to the kind 'TestingInterfaceHolder', which the default branch renamed to "
    "'TestingChassis'. Make the branch's changes again on a new branch created after the rename."
)
SHELF_NAMES_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL = (
    "The kind 'TestingShelf' refers to the kind 'TestingInterfaceHolder', which the branch renamed to "
    "'TestingChassis'. Make the branch's changes again on a new branch without the rename."
)
TAG_NAMES_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL = (
    "The kind 'TestingTag' refers to the kind 'TestingInterfaceHolder', which the default branch renamed to "
    "'TestingChassis'. Make the branch's changes again on a new branch created after the rename."
)
TAG_NAMES_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL = (
    "The kind 'TestingTag' refers to the kind 'TestingInterfaceHolder', which the branch renamed to "
    "'TestingChassis'. Make the branch's changes again on a new branch without the rename."
)

KIND_REFERENCE_CASES: list[PlanCase] = [
    PlanCase(
        name="relationship_added_on_the_branch_with_a_peer_that_the_default_branch_renamed",
        default_branch_changes=[[RENAME_TAG_TO_MARKER], [LABEL_HEIGHT]],
        branch_changes=[[device_tags(TAG)]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_TAG_TO_MARKER],
                operation_positions=[0],
                refusal=DEVICE_TAGS_NAME_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL,
            ),
            StepSummary(operations=[LABEL_HEIGHT], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(device_tags(MARKER))],
    ),
    PlanCase(
        name="relationship_added_on_the_default_branch_with_a_peer_that_the_branch_renamed",
        default_branch_changes=[[device_tags(TAG)]],
        branch_changes=[[RENAME_TAG_TO_LABEL], [LABEL_HEIGHT]],
        default_on_branch=[applied(device_tags(LABEL))],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_TAG_TO_LABEL],
                operation_positions=[0],
                refusal=DEVICE_TAGS_NAME_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL,
            ),
            StepSummary(operations=[LABEL_HEIGHT], operation_positions=[0], checked=False),
        ],
    ),
    PlanCase(
        name="relationship_added_on_the_branch_with_a_peer_that_the_default_branch_renamed_twice",
        default_branch_changes=[[RENAME_TAG_TO_LABEL], [RENAME_LABEL_TO_MARKER]],
        branch_changes=[[device_tags(TAG)]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_TAG_TO_LABEL],
                operation_positions=[0],
                refusal=DEVICE_TAGS_NAME_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL,
            ),
            StepSummary(operations=[RENAME_LABEL_TO_MARKER], operation_positions=[0], checked=False),
        ],
        branch_on_default=[applied(device_tags(MARKER))],
    ),
    PlanCase(
        name="relationship_added_on_the_branch_whose_peer_a_later_schema_change_of_the_branch_moves",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[device_tags(TAG)], [MOVE_DEVICE_TAGS_TO_SFP]],
        default_on_branch=[applied(RENAME_TAG_TO_MARKER)],
        branch_on_default=[applied(device_tags(MARKER)), applied(MOVE_DEVICE_TAGS_TO_SFP)],
    ),
    PlanCase(
        name="relationship_from_before_the_branch_that_the_branch_gave_a_peer_that_the_default_branch_renamed",
        default_branch_changes=[[RENAME_TAG_TO_MARKER]],
        branch_changes=[[move_spare_sfps(TAG)]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_TAG_TO_MARKER],
                operation_positions=[0],
                refusal=(
                    "The relationship 'spare_sfps' of 'TestingDevice' refers to the kind 'TestingTag', which the "
                    "default branch renamed to 'TestingMarker'. Make the branch's changes again on a new branch "
                    "created after the rename."
                ),
            )
        ],
        branch_on_default=[applied(move_spare_sfps(MARKER))],
    ),
    PlanCase(
        name="relationship_added_on_the_default_branch_whose_peer_a_later_schema_change_of_the_default_branch_moves",
        default_branch_changes=[[device_tags(TAG)], [MOVE_DEVICE_TAGS_TO_SFP]],
        branch_changes=[[RENAME_TAG_TO_LABEL]],
        default_on_branch=[applied(device_tags(LABEL)), applied(MOVE_DEVICE_TAGS_TO_SFP)],
        branch_on_default=[applied(RENAME_TAG_TO_LABEL)],
    ),
    PlanCase(
        name="kind_added_on_the_branch_that_inherits_from_a_generic_that_the_default_branch_renamed",
        default_branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        branch_changes=[[shelf(INTERFACE_HOLDER)]],
        default_on_branch=[
            StepSummary(
                operations=RENAME_INTERFACE_HOLDER_TO_CHASSIS,
                operation_positions=[0, 1, 2],
                refusal=SHELF_NAMES_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL,
            )
        ],
        branch_on_default=[applied(shelf(CHASSIS))],
    ),
    PlanCase(
        name="kind_added_on_the_default_branch_that_inherits_from_a_generic_that_the_branch_renamed",
        default_branch_changes=[[shelf(INTERFACE_HOLDER)]],
        branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        default_on_branch=[applied(shelf(CHASSIS))],
        branch_on_default=[
            StepSummary(
                operations=RENAME_INTERFACE_HOLDER_TO_CHASSIS,
                operation_positions=[0, 1, 2],
                refusal=SHELF_NAMES_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="generic_renamed_on_both_sides_to_the_same_name_is_refused",
        default_branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_CHASSIS_TO_CHASSIS, *RENAME_INTERFACE_HOLDER_TO_CHASSIS[1:]],
                operation_positions=[0, 1, 2],
                refusal=INTERFACE_HOLDER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_CHASSIS_TO_CHASSIS, *RENAME_INTERFACE_HOLDER_TO_CHASSIS[1:]],
                operation_positions=[0, 1, 2],
                refusal=INTERFACE_HOLDER_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="kind_that_the_branch_made_inherit_from_a_generic_that_the_default_branch_renamed",
        default_branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        branch_changes=[[tag_inherits(INTERFACE_HOLDER)]],
        default_on_branch=[
            StepSummary(
                operations=RENAME_INTERFACE_HOLDER_TO_CHASSIS,
                operation_positions=[0, 1, 2],
                refusal=TAG_NAMES_A_KIND_THAT_THE_DEFAULT_BRANCH_RENAMED_REFUSAL,
            )
        ],
        branch_on_default=[applied(tag_inherits(CHASSIS))],
    ),
    PlanCase(
        name="kind_that_the_default_branch_made_inherit_from_a_generic_that_the_branch_renamed",
        default_branch_changes=[[tag_inherits(INTERFACE_HOLDER)]],
        branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        default_on_branch=[applied(tag_inherits(CHASSIS))],
        branch_on_default=[
            StepSummary(
                operations=RENAME_INTERFACE_HOLDER_TO_CHASSIS,
                operation_positions=[0, 1, 2],
                refusal=TAG_NAMES_A_KIND_THAT_THE_BRANCH_RENAMED_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="kind_added_on_the_branch_that_inherits_a_relationship_to_a_kind_that_the_default_branch_renamed",
        default_branch_changes=[RENAME_INTERFACE_HOLDER_TO_CHASSIS],
        branch_changes=[[ADD_LAG_INTERFACE]],
        default_on_branch=[applied(*RENAME_INTERFACE_HOLDER_TO_CHASSIS)],
        branch_on_default=[applied(ADD_LAG_INTERFACE)],
    ),
    PlanCase(
        name="generic_added_on_the_branch_that_a_kind_renamed_on_the_default_branch_inherits_from",
        default_branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        branch_changes=[
            [
                ADD_PLUGGABLE,
                set_kind_property(kind=PHYSICAL_INTERFACE, property_name="inherit_from", value=[INTERFACE, PLUGGABLE]),
            ]
        ],
        default_on_branch=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
        branch_on_default=[
            applied(
                ADD_PLUGGABLE,
                set_kind_property(kind=PHYSICAL_PORT, property_name="inherit_from", value=[INTERFACE, PLUGGABLE]),
            )
        ],
    ),
    PlanCase(
        name="generic_added_on_the_default_branch_that_a_kind_renamed_on_the_branch_inherits_from",
        default_branch_changes=[
            [
                ADD_PLUGGABLE,
                set_kind_property(kind=PHYSICAL_INTERFACE, property_name="inherit_from", value=[INTERFACE, PLUGGABLE]),
            ]
        ],
        branch_changes=[RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT],
        default_on_branch=[
            applied(
                ADD_PLUGGABLE,
                set_kind_property(kind=PHYSICAL_PORT, property_name="inherit_from", value=[INTERFACE, PLUGGABLE]),
            )
        ],
        branch_on_default=[applied(*RENAME_PHYSICAL_INTERFACE_TO_PHYSICAL_PORT)],
    ),
]

PLAN_CASES: list[PlanCase] = [
    *REMOVAL_CASES,
    *ADDITION_CASES,
    *RENAME_CASES,
    *MOVED_NAME_CASES,
    *CONFLICT_CASES,
    *NUMBER_POOL_CASES,
    *KIND_REFERENCE_CASES,
    *FIELD_OF_RENAMED_KIND_CASES,
]


def plan_case(*, base_schema: SchemaBranch, case: PlanCase) -> SchemaReplayPlan:
    sides = build_sides(
        base_schema=base_schema,
        default_branch_changes=case.default_branch_changes,
        branch_changes=case.branch_changes,
    )
    return plan_sides(sides, SchemaConflictResolutions(resolutions=case.resolutions))


def final_attribute_kind(*, schema: SchemaBranch, kind: str, name: str) -> str | None:
    attribute = schema.get(name=kind, duplicate=False).get_attribute_or_none(name=name)
    return None if attribute is None else attribute.kind


def final_relationship_peer_and_identifier(
    *, schema: SchemaBranch, kind: str, name: str
) -> tuple[str, str | None] | None:
    relationship = schema.get(name=kind, duplicate=False).get_relationship_or_none(name=name)
    return None if relationship is None else (relationship.peer, relationship.identifier)


@pytest.mark.xfail(
    strict=True,
    reason="The names of a direction are translated back to the names of the target side without the renames of the "
    "direction's earlier steps, so the removal names 'vendor' after a step that renamed it to 'maker'",
)
def test_attribute_that_the_branch_renamed_then_removed_is_removed_under_its_name_on_the_branch_after_the_rename(
    equivalence_base_schema: SchemaBranch,
) -> None:
    case = PlanCase(
        name="attribute_renamed_on_both_sides_then_removed_on_the_branch",
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[RENAME_MANUFACTURER_TO_MAKER], [remove_device_attribute("maker")]],
        default_on_branch=[],
        branch_on_default=[],
    )

    plan = plan_case(base_schema=equivalence_base_schema, case=case)

    assert summarize_steps(plan.branch_on_default) == [
        applied(rename_device_attribute("vendor", "maker")),
        applied(remove_device_attribute("maker")),
    ]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PLAN_CASES])
def test_steps_of_each_direction(test_case: PlanCase, equivalence_base_schema: SchemaBranch) -> None:
    plan = plan_case(base_schema=equivalence_base_schema, case=test_case)

    assert summarize_steps(plan.default_on_branch) == test_case.default_on_branch
    assert summarize_steps(plan.branch_on_default) == test_case.branch_on_default
    if test_case.final_attribute_kinds is not None:
        assert plan.refusals == []
        assert plan.final_schema is not None
        device = plan.final_schema.get(name=DEVICE, duplicate=False)
        kinds = {attribute.name: attribute.kind for attribute in device.attributes}
        assert {name: kinds.get(name) for name in test_case.final_attribute_kinds} == test_case.final_attribute_kinds
    if test_case.final_attribute_texts is not None:
        assert plan.final_schema is not None
        device = plan.final_schema.get(name=DEVICE, duplicate=False)
        assert {
            name: (device.get_attribute(name=name).label, device.get_attribute(name=name).description)
            for name in test_case.final_attribute_texts
        } == test_case.final_attribute_texts
    if test_case.final_kinds is not None:
        assert plan.refusals == []
        assert plan.final_schema is not None
        assert {
            kind
            for kind in plan.final_schema.node_and_generic_names
            if plan.final_schema.get(name=kind, duplicate=False).namespace == TESTING_NAMESPACE
        } == test_case.final_kinds
    if test_case.final_attributes is not None:
        assert plan.final_schema is not None
        assert {
            (kind, name): final_attribute_kind(schema=plan.final_schema, kind=kind, name=name)
            for kind, name in test_case.final_attributes
        } == test_case.final_attributes
    if test_case.final_relationships is not None:
        assert plan.final_schema is not None
        assert {
            (kind, name): final_relationship_peer_and_identifier(schema=plan.final_schema, kind=kind, name=name)
            for kind, name in test_case.final_relationships
        } == test_case.final_relationships


@pytest.fixture(scope="module")
def location_base_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema with the kinds of a hierarchy of locations, built once for the module, so no test may change it."""
    schema = equivalence_base_schema.duplicate()
    schema_root = LOCATION_SCHEMA.duplicate()
    schema_root.generate_uuid()
    schema.load_schema(schema=schema_root)
    schema.process()
    return schema


RENAME_COUNTRY_TO_NATION = [
    rename_kind(kind=COUNTRY, namespace="Testing", name="Nation"),
    set_kind_property(kind=SITE, property_name="parent", value=NATION),
    set_kind_property(kind=CONTINENT, property_name="children", value=NATION),
]


def city(parent: str) -> SchemaOperation:
    return add_kind(
        kind=CITY,
        definition={
            "name": "City",
            "namespace": "Testing",
            "inherit_from": [LOCATION],
            "parent": parent,
            "children": "",
        },
    )


HIERARCHY_REFERENCE_CASES: list[PlanCase] = [
    PlanCase(
        name="kind_added_on_the_branch_with_a_parent_that_the_default_branch_renamed",
        default_branch_changes=[RENAME_COUNTRY_TO_NATION],
        branch_changes=[[city(COUNTRY)]],
        default_on_branch=[
            StepSummary(
                operations=RENAME_COUNTRY_TO_NATION,
                operation_positions=[0, 1, 2],
                refusal=(
                    "The kind 'TestingCity' refers to the kind 'TestingCountry', which the default branch renamed to "
                    "'TestingNation'. Make the branch's changes again on a new branch created after the rename."
                ),
            )
        ],
        branch_on_default=[applied(city(NATION))],
    ),
    PlanCase(
        name="kind_added_on_the_default_branch_with_a_parent_that_the_branch_renamed",
        default_branch_changes=[[city(COUNTRY)]],
        branch_changes=[RENAME_COUNTRY_TO_NATION],
        default_on_branch=[applied(city(NATION))],
        branch_on_default=[
            StepSummary(
                operations=RENAME_COUNTRY_TO_NATION,
                operation_positions=[0, 1, 2],
                refusal=(
                    "The kind 'TestingCity' refers to the kind 'TestingCountry', which the branch renamed to "
                    "'TestingNation'. Make the branch's changes again on a new branch without the rename."
                ),
            )
        ],
    ),
    PlanCase(
        name="kind_of_a_hierarchy_renamed_on_the_default_branch_while_the_branch_changes_no_kind_of_the_hierarchy",
        default_branch_changes=[RENAME_COUNTRY_TO_NATION],
        branch_changes=[[LABEL_HEIGHT]],
        default_on_branch=[applied(*RENAME_COUNTRY_TO_NATION)],
        branch_on_default=[applied(LABEL_HEIGHT)],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in HIERARCHY_REFERENCE_CASES])
def test_steps_of_each_direction_in_a_schema_with_a_hierarchy(
    test_case: PlanCase, location_base_schema: SchemaBranch
) -> None:
    plan = plan_case(base_schema=location_base_schema, case=test_case)

    assert summarize_steps(plan.default_on_branch) == test_case.default_on_branch
    assert summarize_steps(plan.branch_on_default) == test_case.branch_on_default


@pytest.fixture(scope="module")
def device_tags_base_schema(equivalence_base_schema: SchemaBranch) -> SchemaBranch:
    """The base schema with a second relationship of its own on the device, built once for the module, so no test may change it."""
    schema = equivalence_base_schema.duplicate()
    device = schema.get(name=DEVICE, duplicate=True)
    device.relationships.append(
        RelationshipSchema(
            id="1830d5f2-6c1e-4b7a-9f0d-2a5e8c3b7d41",
            name="tags",
            peer=TAG,
            kind=RelationshipKind.GENERIC,
            cardinality=RelationshipCardinality.MANY,
            optional=True,
        )
    )
    schema.set(name=DEVICE, schema=device)
    schema.process()
    return schema


RENAME_SPARE_SFPS_TO_ITEMS = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="spare_sfps", new_name="items")
RENAME_TAGS_TO_ITEMS = rename_element(kind=DEVICE, section=RELATIONSHIPS, name="tags", new_name="items")
SPARE_SFPS_AND_TAGS_RENAMED_TO_ONE_NAME_REFUSAL = (
    "The branch renamed the relationship 'spare_sfps' of 'TestingDevice' to 'items', and the default branch renamed "
    "the relationship 'tags' of 'TestingDevice' to 'items'. Make the branch's changes again on a new branch without "
    "the rename."
)
TAGS_AND_SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL = (
    "The branch renamed the relationship 'tags' of 'TestingDevice' to 'items', and the default branch renamed the "
    "relationship 'spare_sfps' of 'TestingDevice' to 'items'. Make the branch's changes again on a new branch "
    "without the rename."
)

TWO_RELATIONSHIPS_CASES: list[PlanCase] = [
    PlanCase(
        name="two_relationships_that_each_side_renamed_to_one_name_are_refused",
        default_branch_changes=[[RENAME_TAGS_TO_ITEMS]],
        branch_changes=[[RENAME_SPARE_SFPS_TO_ITEMS]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_TAGS_TO_ITEMS],
                operation_positions=[0],
                refusal=SPARE_SFPS_AND_TAGS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_SPARE_SFPS_TO_ITEMS],
                operation_positions=[0],
                refusal=SPARE_SFPS_AND_TAGS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
    PlanCase(
        name="two_relationships_that_each_side_renamed_to_one_name_are_refused_with_the_renames_swapped",
        default_branch_changes=[[RENAME_SPARE_SFPS_TO_ITEMS]],
        branch_changes=[[RENAME_TAGS_TO_ITEMS]],
        default_on_branch=[
            StepSummary(
                operations=[RENAME_SPARE_SFPS_TO_ITEMS],
                operation_positions=[0],
                refusal=TAGS_AND_SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
        branch_on_default=[
            StepSummary(
                operations=[RENAME_TAGS_TO_ITEMS],
                operation_positions=[0],
                refusal=TAGS_AND_SPARE_SFPS_RENAMED_TO_ONE_NAME_REFUSAL,
            )
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TWO_RELATIONSHIPS_CASES])
def test_steps_of_each_direction_in_a_schema_with_two_relationships_on_a_kind(
    test_case: PlanCase, device_tags_base_schema: SchemaBranch
) -> None:
    plan = plan_case(base_schema=device_tags_base_schema, case=test_case)

    assert summarize_steps(plan.default_on_branch) == test_case.default_on_branch
    assert summarize_steps(plan.branch_on_default) == test_case.branch_on_default


def _reasons_of(cases: Sequence[PlanCase]) -> set[SchemaChangeLeftOutReason]:
    return {
        reason
        for case in cases
        for step in [*case.default_on_branch, *case.branch_on_default]
        for _, reason in step.left_out
    }


def test_the_cases_leave_an_operation_out_for_every_reason() -> None:
    assert _reasons_of(PLAN_CASES) == set(SchemaChangeLeftOutReason)
    assert len(SchemaChangeLeftOutReason) == 11


def test_each_step_holds_its_schema_change_its_direction_and_the_stored_operation_that_it_leaves_out(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[LABEL_WEIGHT, LABEL_HEIGHT], [REMOVE_WEIGHT]],
    )

    plan = plan_sides(sides)

    assert [(step.direction, step.schema_change) for step in plan.default_on_branch] == [
        (DEFAULT_ON_BRANCH, sides.default_branch_changes[0])
    ]
    assert [(step.direction, step.schema_change) for step in plan.branch_on_default] == [
        (BRANCH_ON_DEFAULT, sides.branch_changes[0]),
        (BRANCH_ON_DEFAULT, sides.branch_changes[1]),
    ]
    first_step, second_step = plan.branch_on_default
    assert [(item.position, item.operation) for item in first_step.left_out] == [(0, LABEL_WEIGHT)]
    assert [(item.position, item.operation) for item in second_step.left_out] == [(0, REMOVE_WEIGHT)]


def test_attribute_added_and_removed_on_the_branch_leaves_the_attribute_of_the_default_branch_in_the_final_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_NUMBER], [LABEL_ASSET_TAG], [REMOVE_ASSET_TAG]],
    )

    plan = plan_sides(sides)

    assert plan.refusals == []
    assert plan.final_schema is not None
    device = plan.final_schema.get(name=DEVICE, duplicate=False)
    assert device.get_attribute(name="asset_tag").kind == "Text"


def test_final_schema_is_the_schema_of_the_default_branch_when_the_branch_has_no_schema_change(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(base_schema=equivalence_base_schema, default_branch_changes=[[LABEL_HEIGHT]], branch_changes=[])

    plan = plan_sides(sides)

    assert plan.branch_on_default == ()
    assert plan.final_schema is sides.default_branch_schema


def test_refused_plan_lists_its_refused_steps_and_holds_no_final_schema(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[RENAME_MANUFACTURER_TO_VENDOR]],
        branch_changes=[[LABEL_HEIGHT], [RENAME_MANUFACTURER_TO_MAKER], [LABEL_WEIGHT]],
    )

    plan = plan_sides(sides)

    assert plan.refusals == [plan.default_on_branch[0], plan.branch_on_default[1]]
    assert [step.refusal for step in plan.refusals] == [
        MANUFACTURER_RENAMED_ON_BOTH_SIDES_REFUSAL,
        MANUFACTURER_RENAMED_ON_BOTH_SIDES_REFUSAL,
    ]
    assert plan.final_schema is None
    assert [step.candidate is None for step in plan.branch_on_default] == [False, True, True]
    assert [step.last_schema for step in plan.branch_on_default] == [None, None, None]


@dataclass(frozen=True)
class InstanceValueCase:
    name: str
    default_branch_values: dict[str, str | int]
    branch_values: dict[str, str | int]
    """The values that each side holds on the attribute it added, set after its schema change was applied."""


INSTANCE_VALUE_CASES: list[InstanceValueCase] = [
    InstanceValueCase(
        name="order_weight", default_branch_values={"order_weight": 7000}, branch_values={"order_weight": 9000}
    ),
    InstanceValueCase(
        name="id",
        default_branch_values={"id": "18a6f4c2-6f0b-4b6e-9d3a-0c5e7a1b2d31"},
        branch_values={"id": "18a6f4c2-6f0b-4b6e-9d3a-0c5e7a1b2d32"},
    ),
]


def _with_attribute_values(
    *, schema: SchemaBranch, kind: str, attribute_name: str, values: dict[str, str | int]
) -> SchemaBranch:
    """Return a copy of a schema, with a cache of its own, whose attribute holds these values."""
    copy = schema.duplicate_with_own_cache(name=schema.name)
    node = copy.get(name=kind, duplicate=True)
    attribute = node.get_attribute(name=attribute_name)
    for name, value in values.items():
        setattr(attribute, name, value)
    copy.set(name=kind, schema=node)
    return copy


def _plan_with_values_of_each_side(
    *, sides: Sides, kind: str, attribute_name: str, test_case: InstanceValueCase
) -> SchemaReplayPlan:
    """Plan the merge of two sides after each one set its own values on an attribute that both hold."""
    default_branch_schema = _with_attribute_values(
        schema=sides.default_branch_schema,
        kind=kind,
        attribute_name=attribute_name,
        values=test_case.default_branch_values,
    )
    branch_schema = _with_attribute_values(
        schema=sides.branch_schema, kind=kind, attribute_name=attribute_name, values=test_case.branch_values
    )
    default_branch_attribute = default_branch_schema.get(name=kind, duplicate=False).get_attribute(name=attribute_name)
    branch_attribute = branch_schema.get(name=kind, duplicate=False).get_attribute(name=attribute_name)
    assert {name: getattr(default_branch_attribute, name) for name in test_case.default_branch_values} == (
        test_case.default_branch_values
    )
    assert {name: getattr(branch_attribute, name) for name in test_case.branch_values} == test_case.branch_values
    return build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=sides.base_schema,
        default_branch_schema=default_branch_schema,
        branch_schema=branch_schema,
        default_branch_changes=sides.default_branch_changes,
        branch_changes=sides.branch_changes,
        resolutions=NO_CONFLICT,
    )


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INSTANCE_VALUE_CASES])
def test_attribute_added_on_both_sides_that_differs_only_by_a_value_of_its_side_is_refused(
    test_case: InstanceValueCase, equivalence_base_schema: SchemaBranch
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[ASSET_TAG_TEXT]],
        branch_changes=[[ASSET_TAG_TEXT]],
    )

    plan = _plan_with_values_of_each_side(sides=sides, kind=DEVICE, attribute_name="asset_tag", test_case=test_case)

    refused = StepSummary(
        operations=[ASSET_TAG_TEXT], operation_positions=[0], refusal=ASSET_TAG_ADDED_ON_BOTH_SIDES_REFUSAL
    )
    assert summarize_steps(plan.default_on_branch) == [refused]
    assert summarize_steps(plan.branch_on_default) == [refused]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in INSTANCE_VALUE_CASES])
def test_kind_added_on_both_sides_whose_attribute_differs_only_by_a_value_of_its_side_is_left_out(
    test_case: InstanceValueCase, equivalence_base_schema: SchemaBranch
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema, default_branch_changes=[[ADD_RACK]], branch_changes=[[ADD_RACK]]
    )

    plan = _plan_with_values_of_each_side(sides=sides, kind=RACK, attribute_name="name", test_case=test_case)

    assert summarize_steps(plan.default_on_branch) == [left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH)]
    assert summarize_steps(plan.branch_on_default) == [
        left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH)
    ]


def test_kind_added_on_both_sides_is_compared_with_the_parameters_of_the_last_kind_of_each_attribute(
    equivalence_base_schema: SchemaBranch,
) -> None:
    default_branch_changes = side_schema_changes(
        [[ADD_RACK_WITH_A_TEXT_SERIAL]], first_version=DEFAULT_BRANCH_FIRST_VERSION
    )
    branch_changes = side_schema_changes(
        [[ADD_RACK_WITH_A_NUMBER_SERIAL], [RACK_SERIAL_KIND_TEXT]], first_version=BRANCH_FIRST_VERSION
    )
    # Each side gets a cache of its own, and its attribute an ID before any later change, as a stored schema holds it.
    default_branch_schema = _with_attribute_values(
        schema=schema_after(
            schema=equivalence_base_schema.duplicate_with_own_cache(name="main"), schema_changes=default_branch_changes
        ),
        kind=RACK,
        attribute_name="serial",
        values={"id": "18a6f4c2-6f0b-4b6e-9d3a-0c5e7a1b2d31"},
    )
    branch_schema_after_the_addition = _with_attribute_values(
        schema=schema_after(
            schema=equivalence_base_schema.duplicate_with_own_cache(name="branch"), schema_changes=branch_changes[:1]
        ),
        kind=RACK,
        attribute_name="serial",
        values={"id": "18a6f4c2-6f0b-4b6e-9d3a-0c5e7a1b2d32"},
    )
    branch_schema = schema_after(schema=branch_schema_after_the_addition, schema_changes=branch_changes[1:])
    default_branch_attribute = default_branch_schema.get(name=RACK, duplicate=False).get_attribute(name="serial")
    branch_attribute = branch_schema.get(name=RACK, duplicate=False).get_attribute(name="serial")
    assert (default_branch_attribute.kind, type(default_branch_attribute.parameters)) == (
        "Text",
        TextAttributeParameters,
    )
    assert (branch_attribute.kind, type(branch_attribute.parameters)) == ("Text", NumberAttributeParameters)

    plan = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=equivalence_base_schema,
        default_branch_schema=default_branch_schema,
        branch_schema=branch_schema,
        default_branch_changes=default_branch_changes,
        branch_changes=branch_changes,
        resolutions=NO_CONFLICT,
    )

    assert plan.refusals == []
    assert summarize_steps(plan.default_on_branch) == [left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH)]
    assert summarize_steps(plan.branch_on_default) == [
        left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH),
        left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH),
    ]


PLACE = "TestingPlace"
ROOM = "TestingRoom"
BIN = "TestingBin"
SHOWN_IN_MENU_BY_DEFAULT = True
"""The value that the database stores for a kind whose definition does not say whether the menu shows it."""


def rack_in_menu(include_in_menu: bool) -> SchemaOperation:
    return add_kind(
        kind=RACK,
        definition={
            "name": "Rack",
            "namespace": "Testing",
            "include_in_menu": include_in_menu,
            "attributes": [{"name": "name", "kind": "Text"}],
        },
    )


ADD_PLACE = add_kind(
    kind=PLACE,
    node_type=SchemaOperationNodeType.GENERIC,
    definition={
        "name": "Place",
        "namespace": "Testing",
        "hierarchical": True,
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "code", "kind": "Text", "optional": True}],
        "relationships": [RACK_TAGS],
    },
)
ADD_ROOM = add_kind(
    kind=ROOM,
    definition={"name": "Room", "namespace": "Testing", "inherit_from": [PLACE], "parent": "", "children": BIN},
)
ADD_BIN = add_kind(
    kind=BIN,
    definition={"name": "Bin", "namespace": "Testing", "inherit_from": [PLACE], "parent": ROOM, "children": ""},
)
ADD_BIN_WITH_ITS_OWN_CODE = add_kind(
    kind=BIN,
    definition={
        "name": "Bin",
        "namespace": "Testing",
        "inherit_from": [PLACE],
        "parent": ROOM,
        "children": "",
        "attributes": [{"name": "code", "kind": "Text", "optional": True, "label": "Shelf code"}],
    },
)
RACK_ADDED_WITH_ANOTHER_MENU_VALUE_REFUSAL = (
    "Both branches added the kind 'TestingRack' with different values of: include_in_menu. Set the same values on the "
    "branch, or rename the kind on the branch."
)
BIN_ADDED_WITH_ANOTHER_ATTRIBUTE_REFUSAL = (
    "Both branches added the kind 'TestingBin' with different values of: attributes. Set the same values on the "
    "branch, or rename the kind on the branch."
)


@dataclass(frozen=True)
class StoredKindsCase:
    """Kinds that both sides added, whose schemas are the ones that a side reads from the database."""

    name: str
    default_branch_changes: list[list[SchemaOperation]]
    branch_changes: list[list[SchemaOperation]]
    refusals: frozenset[str] = frozenset()
    """The refusals of both directions; without one, each step leaves out all of its operations."""


STORED_KINDS_CASES: list[StoredKindsCase] = [
    StoredKindsCase(
        name="kind_that_does_not_set_the_menu", default_branch_changes=[[ADD_RACK]], branch_changes=[[ADD_RACK]]
    ),
    StoredKindsCase(
        name="kind_whose_menu_value_only_one_side_sets_to_the_default",
        default_branch_changes=[[rack_in_menu(include_in_menu=True)]],
        branch_changes=[[ADD_RACK]],
    ),
    StoredKindsCase(
        name="kind_left_out_of_the_menu_on_the_default_branch",
        default_branch_changes=[[rack_in_menu(include_in_menu=False)]],
        branch_changes=[[ADD_RACK]],
        refusals=frozenset({RACK_ADDED_WITH_ANOTHER_MENU_VALUE_REFUSAL}),
    ),
    StoredKindsCase(
        name="kind_left_out_of_the_menu_on_the_branch",
        default_branch_changes=[[ADD_RACK]],
        branch_changes=[[rack_in_menu(include_in_menu=False)]],
        refusals=frozenset({RACK_ADDED_WITH_ANOTHER_MENU_VALUE_REFUSAL}),
    ),
    StoredKindsCase(
        name="generic_and_the_kinds_that_inherit_from_it",
        default_branch_changes=[[ADD_PLACE, ADD_BIN, ADD_ROOM]],
        branch_changes=[[ADD_PLACE, ADD_BIN, ADD_ROOM]],
    ),
    StoredKindsCase(
        name="generic_and_the_kinds_that_inherit_from_it_added_by_two_loads_on_the_branch",
        default_branch_changes=[[ADD_PLACE, ADD_BIN, ADD_ROOM]],
        branch_changes=[[ADD_PLACE], [ADD_BIN, ADD_ROOM]],
    ),
    StoredKindsCase(
        name="attribute_of_the_generic_that_the_kind_of_the_branch_defines_again",
        default_branch_changes=[[ADD_PLACE, ADD_BIN, ADD_ROOM]],
        branch_changes=[[ADD_PLACE, ADD_BIN_WITH_ITS_OWN_CODE, ADD_ROOM]],
        refusals=frozenset({BIN_ADDED_WITH_ANOTHER_ATTRIBUTE_REFUSAL}),
    ),
]


def _as_read_from_the_database(schema: SchemaBranch) -> SchemaBranch:
    """Return a copy of a schema whose added kinds hold the default of the menu, and their attributes and relationships in another order."""
    copy = schema.duplicate_with_own_cache(name=schema.name)
    for kind in (RACK, PLACE, ROOM, BIN):
        if not copy.has(name=kind):
            continue
        node = copy.get(name=kind, duplicate=True)
        if node.include_in_menu is None:
            node.include_in_menu = SHOWN_IN_MENU_BY_DEFAULT
        node.attributes.reverse()
        node.relationships.reverse()
        copy.set(name=kind, schema=node)
    return copy


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in STORED_KINDS_CASES])
def test_kinds_added_on_both_sides_are_compared_with_the_values_that_the_database_stores(
    test_case: StoredKindsCase, equivalence_base_schema: SchemaBranch
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=test_case.default_branch_changes,
        branch_changes=test_case.branch_changes,
    )

    plan = plan_sides(
        replace(
            sides,
            default_branch_schema=_as_read_from_the_database(schema=sides.default_branch_schema),
            branch_schema=_as_read_from_the_database(schema=sides.branch_schema),
        )
    )

    assert {step.refusal for step in plan.refusals} == test_case.refusals
    if not test_case.refusals:
        assert [step.operations for step in (*plan.default_on_branch, *plan.branch_on_default)] == [()] * (
            len(test_case.default_branch_changes) + len(test_case.branch_changes)
        )


def _with_number_pool_id(*, schema: SchemaBranch, kind: str, number_pool_id: str) -> SchemaBranch:
    copy = schema.duplicate_with_own_cache(name=schema.name)
    node = copy.get(name=kind, duplicate=True)
    parameters = node.get_attribute(name="counter").parameters
    assert isinstance(parameters, NumberPoolParameters)
    parameters.number_pool_id = number_pool_id
    copy.set(name=kind, schema=node)
    return copy


def _number_pool_id(schema: SchemaBranch, kind: str) -> str | None:
    parameters = schema.get(name=kind, duplicate=False).get_attribute(name="counter").parameters
    assert isinstance(parameters, NumberPoolParameters)
    return parameters.number_pool_id


def _plan_with_a_number_pool_of_each_side(*, sides: Sides, kind: str) -> SchemaReplayPlan:
    """Plan the merge of two sides after each one created its own number pool for the attribute `counter` that both hold."""
    default_branch_schema = _with_number_pool_id(
        schema=sides.default_branch_schema, kind=kind, number_pool_id="5d0c1b7e-2a4f-4c8b-9e6d-3f1a2b4c5d61"
    )
    branch_schema = _with_number_pool_id(
        schema=sides.branch_schema, kind=kind, number_pool_id="5d0c1b7e-2a4f-4c8b-9e6d-3f1a2b4c5d62"
    )
    assert _number_pool_id(default_branch_schema, kind) == "5d0c1b7e-2a4f-4c8b-9e6d-3f1a2b4c5d61"
    assert _number_pool_id(branch_schema, kind) == "5d0c1b7e-2a4f-4c8b-9e6d-3f1a2b4c5d62"
    return build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=sides.base_schema,
        default_branch_schema=default_branch_schema,
        branch_schema=branch_schema,
        default_branch_changes=sides.default_branch_changes,
        branch_changes=sides.branch_changes,
        resolutions=NO_CONFLICT,
    )


def test_number_pool_attribute_added_on_both_sides_that_differs_only_by_its_number_pool_is_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema, default_branch_changes=[[COUNTER]], branch_changes=[[COUNTER]]
    )

    plan = _plan_with_a_number_pool_of_each_side(sides=sides, kind=TAG)

    refused = StepSummary(
        operations=[COUNTER],
        operation_positions=[0],
        refusal=(
            "Both branches added the attribute 'counter' of 'TestingTag'. Remove it on the branch, or rename it on the "
            "branch."
        ),
    )
    assert summarize_steps(plan.default_on_branch) == [refused]
    assert summarize_steps(plan.branch_on_default) == [refused]


def test_kind_added_on_both_sides_whose_number_pool_attribute_differs_only_by_its_number_pool_is_left_out(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[ADD_RACK_WITH_A_COUNTER]],
        branch_changes=[[ADD_RACK_WITH_A_COUNTER]],
    )

    plan = _plan_with_a_number_pool_of_each_side(sides=sides, kind=RACK)

    assert summarize_steps(plan.default_on_branch) == [left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH)]
    assert summarize_steps(plan.branch_on_default) == [
        left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH)
    ]


def test_step_with_no_operation_to_apply_holds_the_schema_before_it_with_an_empty_difference(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[LABEL_HEIGHT], [REMOVE_WEIGHT], [LABEL_TAG_DESCRIPTION]],
    )

    plan = plan_sides(sides)

    first_step, second_step, third_step = plan.branch_on_default
    assert first_step.candidate is not None
    assert second_step.candidate is not None
    assert third_step.candidate is not None
    assert (second_step.operations, second_step.operation_positions) == ((), ())
    assert second_step.candidate.operations == []
    assert second_step.candidate.validation.diff.all == []
    assert (second_step.candidate.validation.migrations, second_step.candidate.validation.constraints) == ([], [])
    assert second_step.candidate.schema.get_hash() == first_step.candidate.schema.get_hash()
    assert plan.final_schema is third_step.candidate.schema
    assert all(step.last_schema is plan.final_schema for step in plan.branch_on_default)
    assert plan.final_schema.get(name=TAG, duplicate=False).get_attribute(name="description").label == "Summary"
    assert plan.final_schema.get(name=DEVICE, duplicate=False).get_attribute(name="height").label == "Rack units"


def test_first_step_with_no_operation_to_apply_holds_the_schema_of_the_target_side(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema, default_branch_changes=[[REMOVE_WEIGHT]], branch_changes=[[REMOVE_WEIGHT]]
    )

    plan = plan_sides(sides)

    (default_on_branch_step,) = plan.default_on_branch
    (branch_on_default_step,) = plan.branch_on_default
    assert default_on_branch_step.candidate is not None
    assert branch_on_default_step.candidate is not None
    assert default_on_branch_step.candidate.schema.get_hash() == sides.branch_schema.get_hash()
    assert branch_on_default_step.candidate.schema.get_hash() == sides.default_branch_schema.get_hash()


def test_step_starts_from_the_schema_of_the_target_side_then_from_the_schema_of_the_step_before_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[LABEL_HEIGHT], [LABEL_TAG_DESCRIPTION]],
        branch_changes=[[LABEL_WEIGHT], [REMOVE_WEIGHT]],
    )

    plan = plan_sides(sides)

    first_on_branch, second_on_branch = plan.default_on_branch
    first_on_default, second_on_default = plan.branch_on_default
    assert first_on_branch.candidate is not None
    assert first_on_default.candidate is not None
    assert first_on_branch.origin_schema is sides.branch_schema
    assert second_on_branch.origin_schema is first_on_branch.candidate.schema
    assert first_on_default.origin_schema is sides.default_branch_schema
    assert second_on_default.origin_schema is first_on_default.candidate.schema


def test_refused_step_holds_the_schema_that_it_starts_from_and_a_step_that_is_not_checked_holds_none(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[LABEL_HEIGHT], [LABEL_WEIGHT], [LABEL_TAG_DESCRIPTION]],
    )

    plan = plan_sides(sides)

    applied_step, refused_step, unchecked_step = plan.branch_on_default
    assert applied_step.candidate is not None
    assert (refused_step.refusal, refused_step.checked) == (WEIGHT_REMOVED_ON_DEFAULT_BRANCH_REFUSAL, True)
    assert refused_step.origin_schema is applied_step.candidate.schema
    assert (unchecked_step.checked, unchecked_step.origin_schema) == (False, None)


MAKE_MANUFACTURER_BRANCH_AGNOSTIC = set_device_attribute("manufacturer", "branch", "agnostic")


@dataclass(frozen=True)
class UpdateSupportCase:
    name: str
    source: SchemaChangeSource
    refusal: str | None
    enforce_update_support: bool | None
    """What the validation of the candidate holds; `None` when the step has no candidate."""


UPDATE_SUPPORT_CASES: list[UpdateSupportCase] = [
    UpdateSupportCase(
        name="core_schema_update_is_checked_without_update_support",
        source=SchemaChangeSource.CORE_SCHEMA_UPDATE,
        refusal=None,
        enforce_update_support=False,
    ),
    UpdateSupportCase(
        name="user_schema_change_is_refused",
        source=SchemaChangeSource.USER,
        refusal="'not_supported': TestingDevice manufacturer None",
        enforce_update_support=None,
    ),
    UpdateSupportCase(
        name="upgrade_schema_change_is_checked_without_update_support",
        source=SchemaChangeSource.UPGRADE,
        refusal=None,
        enforce_update_support=False,
    ),
]


UPDATE_SUPPORT_RUNS = [
    *[pytest.param(tc, DEFAULT_ON_BRANCH, id=f"{tc.name}-{DEFAULT_ON_BRANCH.value}") for tc in UPDATE_SUPPORT_CASES],
    pytest.param(
        UPDATE_SUPPORT_CASES[1], BRANCH_ON_DEFAULT, id=f"{UPDATE_SUPPORT_CASES[1].name}-{BRANCH_ON_DEFAULT.value}"
    ),
]


@pytest.mark.parametrize(("test_case", "direction"), UPDATE_SUPPORT_RUNS)
def test_change_of_a_property_without_update_support(
    test_case: UpdateSupportCase, direction: SchemaChangeStepDirection, equivalence_base_schema: SchemaBranch
) -> None:
    schema_change = stored_schema_change(
        version=1, operations=[MAKE_MANUFACTURER_BRANCH_AGNOSTIC], source=test_case.source
    )
    changed_schema = schema_after(schema=equivalence_base_schema, schema_changes=[schema_change])
    is_default_on_branch = direction == DEFAULT_ON_BRANCH

    plan = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=equivalence_base_schema,
        default_branch_schema=changed_schema if is_default_on_branch else equivalence_base_schema,
        branch_schema=equivalence_base_schema if is_default_on_branch else changed_schema,
        default_branch_changes=[schema_change] if is_default_on_branch else [],
        branch_changes=[] if is_default_on_branch else [schema_change],
        resolutions=NO_CONFLICT,
    )

    (step,) = plan.default_on_branch if is_default_on_branch else plan.branch_on_default
    assert step.refusal == test_case.refusal
    assert (None if step.candidate is None else step.candidate.validation.enforce_update_support) == (
        test_case.enforce_update_support
    )
    assert summarize_steps([step]) == [
        StepSummary(operations=[MAKE_MANUFACTURER_BRANCH_AGNOSTIC], operation_positions=[0], refusal=test_case.refusal)
    ]


MANUFACTURER_MAX_LENGTH = (
    "attribute.parameters.max_length.update",
    "schema/TestingDevice/manufacturer/parameters.max_length",
)
PART_NUMBER_UNIQUE = ("attribute.unique.update", "schema/TestingDevice/part_number/unique")
DEVICE_UNIQUENESS_CONSTRAINTS = ("node.uniqueness_constraints.update", "schema/TestingDevice/uniqueness_constraints")
PART_NUMBER_RENAME = ("attribute.name.update", "schema/TestingDevice/pn/name")


@dataclass(frozen=True)
class ReplacedConstraintsCase:
    name: str
    schema_changes: list[list[SchemaOperation]]
    constraints: list[list[tuple[str, str]]]
    """The name and the schema path of each constraint of each step, sorted."""

    replaced_constraints: list[list[tuple[str, str]]]
    """The name and the schema path of each constraint of each step that a later step replaces, sorted."""


REPLACED_CONSTRAINTS_CASES: list[ReplacedConstraintsCase] = [
    ReplacedConstraintsCase(
        name="max_length_set_twice",
        schema_changes=[
            [set_device_attribute("manufacturer", "parameters.max_length", 10)],
            [set_device_attribute("manufacturer", "parameters.max_length", 50)],
        ],
        constraints=[[MANUFACTURER_MAX_LENGTH], [MANUFACTURER_MAX_LENGTH]],
        replaced_constraints=[[MANUFACTURER_MAX_LENGTH], []],
    ),
    ReplacedConstraintsCase(
        name="attribute_made_unique_then_renamed",
        schema_changes=[
            [
                set_device_attribute("part_number", "unique", True),
                set_device_attribute("manufacturer", "parameters.max_length", 20),
            ],
            [rename_device_attribute("part_number", "pn")],
        ],
        constraints=[
            [MANUFACTURER_MAX_LENGTH, PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS],
            [PART_NUMBER_RENAME, DEVICE_UNIQUENESS_CONSTRAINTS],
        ],
        replaced_constraints=[[PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS], []],
    ),
    ReplacedConstraintsCase(
        name="attribute_made_unique_then_not_unique",
        schema_changes=[
            [set_device_attribute("part_number", "unique", True)],
            [
                set_device_attribute("part_number", "unique", False),
                set_kind_property(kind=DEVICE, property_name="uniqueness_constraints", value=[["name__value"]]),
            ],
        ],
        constraints=[
            [PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS],
            [PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS],
        ],
        replaced_constraints=[[PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS], []],
    ),
    ReplacedConstraintsCase(
        name="attribute_made_unique_then_removed",
        schema_changes=[
            [set_device_attribute("part_number", "unique", True)],
            [LABEL_HEIGHT],
            [remove_device_attribute("part_number")],
        ],
        constraints=[
            [PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS],
            [],
            [("node.attribute.remove", "schema/TestingDevice/part_number"), DEVICE_UNIQUENESS_CONSTRAINTS],
        ],
        replaced_constraints=[[PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS], [], []],
    ),
    ReplacedConstraintsCase(
        name="attribute_made_unique_then_given_a_label",
        schema_changes=[
            [set_device_attribute("part_number", "unique", True)],
            [set_device_attribute("part_number", "label", "Part")],
        ],
        constraints=[[PART_NUMBER_UNIQUE, DEVICE_UNIQUENESS_CONSTRAINTS], []],
        replaced_constraints=[[], []],
    ),
    ReplacedConstraintsCase(
        name="constraint_of_a_kind_that_a_later_step_removes",
        schema_changes=[
            [
                set_element_property(
                    kind=TAG, section=ATTRIBUTES, name="description", property_name="parameters.max_length", value=10
                )
            ],
            [REMOVE_TAG],
        ],
        constraints=[
            [("attribute.parameters.max_length.update", "schema/TestingTag/description/parameters.max_length")],
            [],
        ],
        replaced_constraints=[
            [("attribute.parameters.max_length.update", "schema/TestingTag/description/parameters.max_length")],
            [],
        ],
    ),
    ReplacedConstraintsCase(
        name="constraint_of_a_kind_that_a_later_step_renames",
        schema_changes=[
            [
                set_element_property(
                    kind=TAG, section=ATTRIBUTES, name="description", property_name="parameters.max_length", value=10
                )
            ],
            [RENAME_TAG_TO_LABEL],
        ],
        constraints=[
            [("attribute.parameters.max_length.update", "schema/TestingTag/description/parameters.max_length")],
            [("node.name.update", "schema/TestingLabel/name")],
        ],
        replaced_constraints=[
            [("attribute.parameters.max_length.update", "schema/TestingTag/description/parameters.max_length")],
            [],
        ],
    ),
]


def _constraints_of(step: PlannedStep, *, replaced_only: bool) -> list[tuple[str, str]]:
    assert step.candidate is not None
    return sorted(
        (constraint.constraint_name, constraint.path.get_path())
        for constraint in step.candidate.validation.constraints
        if not replaced_only or constraint.path in step.replaced_constraints
    )


REPLACED_CONSTRAINTS_RUNS = [
    *[
        pytest.param(tc, DEFAULT_ON_BRANCH, id=f"{tc.name}-{DEFAULT_ON_BRANCH.value}")
        for tc in REPLACED_CONSTRAINTS_CASES
    ],
    pytest.param(
        REPLACED_CONSTRAINTS_CASES[0],
        BRANCH_ON_DEFAULT,
        id=f"{REPLACED_CONSTRAINTS_CASES[0].name}-{BRANCH_ON_DEFAULT.value}",
    ),
]


@pytest.mark.parametrize(("test_case", "direction"), REPLACED_CONSTRAINTS_RUNS)
def test_constraints_that_a_later_step_of_the_same_direction_replaces(
    test_case: ReplacedConstraintsCase, direction: SchemaChangeStepDirection, equivalence_base_schema: SchemaBranch
) -> None:
    is_default_on_branch = direction == DEFAULT_ON_BRANCH
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=test_case.schema_changes if is_default_on_branch else [],
        branch_changes=[] if is_default_on_branch else test_case.schema_changes,
    )

    plan = plan_sides(sides)

    steps = plan.default_on_branch if is_default_on_branch else plan.branch_on_default
    assert [step.refusal for step in steps] == [None] * len(test_case.schema_changes)
    assert [_constraints_of(step, replaced_only=False) for step in steps] == [
        sorted(constraints) for constraints in test_case.constraints
    ]
    assert [_constraints_of(step, replaced_only=True) for step in steps] == [
        sorted(constraints) for constraints in test_case.replaced_constraints
    ]
    assert [len(step.replaced_constraints) for step in steps] == [
        len(constraints) for constraints in test_case.replaced_constraints
    ]


@pytest.fixture(scope="module")
def sides_that_leave_operations_out(equivalence_base_schema: SchemaBranch) -> Sides:
    """Two sides whose schema changes leave operations out of each other, built once for the module, so no test may change them."""
    return build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT, RENAME_MANUFACTURER_TO_VENDOR], [ADD_RACK]],
        branch_changes=[[LABEL_WEIGHT, LABEL_MANUFACTURER], [REMOVE_WEIGHT, ADD_RACK, LABEL_HEIGHT]],
    )


@pytest.fixture(scope="module")
def plan_that_leaves_operations_out(sides_that_leave_operations_out: Sides) -> SchemaReplayPlan:
    """The plan of the sides above, built once for the module, so no test may change it."""
    return plan_sides(sides_that_leave_operations_out)


@pytest.mark.parametrize("direction", [DEFAULT_ON_BRANCH, BRANCH_ON_DEFAULT], ids=lambda direction: direction.value)
def test_one_direction_planned_alone_gives_the_steps_of_the_plan(
    direction: SchemaChangeStepDirection,
    sides_that_leave_operations_out: Sides,
    plan_that_leaves_operations_out: SchemaReplayPlan,
) -> None:
    sides = sides_that_leave_operations_out
    plan = plan_that_leaves_operations_out
    is_default_on_branch = direction == DEFAULT_ON_BRANCH

    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=direction,
        saves_schema=not is_default_on_branch,
        base_schema=sides.base_schema,
        target_schema=sides.branch_schema if is_default_on_branch else sides.default_branch_schema,
        target_changes=sides.branch_changes if is_default_on_branch else sides.default_branch_changes,
        changes=sides.default_branch_changes if is_default_on_branch else sides.branch_changes,
        resolutions=NO_CONFLICT,
    )

    planned = plan.default_on_branch if is_default_on_branch else plan.branch_on_default
    assert summarize_steps(steps) == summarize_steps(planned)
    assert [(step.direction, step.schema_change) for step in steps] == [
        (step.direction, step.schema_change) for step in planned
    ]
    assert [step.candidate is not None for step in steps] == [True, True]
    assert [step.candidate.schema.get_hash() for step in steps if step.candidate is not None] == [
        step.candidate.schema.get_hash() for step in planned if step.candidate is not None
    ]


def test_only_the_steps_on_the_default_branch_save_the_schema(
    plan_that_leaves_operations_out: SchemaReplayPlan,
) -> None:
    plan = plan_that_leaves_operations_out

    assert summarize_steps(plan.default_on_branch) == [
        StepSummary(
            operations=[RENAME_MANUFACTURER_TO_VENDOR],
            operation_positions=[1],
            left_out=[(0, SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_BRANCH)],
        ),
        left_out(SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_BRANCH),
    ]
    assert summarize_steps(plan.branch_on_default) == [
        StepSummary(
            operations=[set_device_attribute("vendor", "label", "Maker")],
            operation_positions=[1],
            left_out=[(0, SchemaChangeLeftOutReason.REMOVED_ON_DEFAULT_BRANCH)],
        ),
        StepSummary(
            operations=[LABEL_HEIGHT],
            operation_positions=[2],
            left_out=[
                (0, SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH),
                (1, SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH),
            ],
        ),
    ]
    assert [step.saves_schema for step in plan.default_on_branch] == [False, False]
    assert [step.saves_schema for step in plan.branch_on_default] == [True, True]


def test_schema_change_planned_directly_on_a_schema_applies_every_operation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    default_branch_schema = schema_after(
        schema=equivalence_base_schema,
        schema_changes=[stored_schema_change(version=1, operations=[RENAME_MANUFACTURER_TO_VENDOR])],
    )
    schema_change = stored_schema_change(
        version=2,
        operations=[set_device_attribute("vendor", "label", "Maker"), ASSET_TAG_TEXT, REMOVE_WEIGHT],
    )

    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=SchemaChangeStepDirection.DIRECT,
        saves_schema=True,
        base_schema=default_branch_schema,
        target_schema=default_branch_schema,
        target_changes=[],
        changes=[schema_change],
        resolutions=NO_CONFLICT,
    )

    assert summarize_steps(steps) == [
        applied(set_device_attribute("vendor", "label", "Maker"), ASSET_TAG_TEXT, REMOVE_WEIGHT)
    ]
    (step,) = steps
    assert (step.direction, step.schema_change, step.saves_schema) == (
        SchemaChangeStepDirection.DIRECT,
        schema_change,
        True,
    )
    assert step.candidate is not None
    device = step.candidate.schema.get(name=DEVICE, duplicate=False)
    assert device.get_attribute(name="vendor").label == "Maker"
    assert sorted(attribute.name for attribute in device.attributes) == [
        "airflow",
        "asset_tag",
        "height",
        "name",
        "part_number",
        "vendor",
    ]


def test_schema_change_planned_directly_on_a_schema_that_lacks_an_element_it_names_is_refused(
    equivalence_base_schema: SchemaBranch,
) -> None:
    schema_change = stored_schema_change(
        version=1, operations=[LABEL_HEIGHT, set_device_attribute("serial", "label", "Serial")]
    )

    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=SchemaChangeStepDirection.DIRECT,
        saves_schema=True,
        base_schema=equivalence_base_schema,
        target_schema=equivalence_base_schema,
        target_changes=[],
        changes=[schema_change],
        resolutions=NO_CONFLICT,
    )

    assert summarize_steps(steps) == [
        StepSummary(
            operations=[LABEL_HEIGHT, set_device_attribute("serial", "label", "Serial")],
            operation_positions=[0, 1],
            refusal=(
                "Schema operation 1 (element_property) names 'serial' in the attributes of the kind TestingDevice, "
                "which the schema does not have. Make the branch's changes again on a new branch, which starts with the "
                "current schema of the default branch."
            ),
        )
    ]
    assert steps[0].candidate is None


def test_schema_change_planned_directly_on_a_schema_is_refused_for_a_conflict_without_a_selection(
    equivalence_base_schema: SchemaBranch,
) -> None:
    schema_change = stored_schema_change(version=1, operations=[BRANCH_LABEL])

    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=SchemaChangeStepDirection.DIRECT,
        saves_schema=True,
        base_schema=equivalence_base_schema,
        target_schema=equivalence_base_schema,
        target_changes=[],
        changes=[schema_change],
        resolutions=SchemaConflictResolutions(resolutions=(manufacturer_label_conflict(None),)),
    )

    assert summarize_steps(steps) == [
        StepSummary(operations=[BRANCH_LABEL], operation_positions=[0], refusal=MANUFACTURER_LABEL_CONFLICT_REFUSAL)
    ]


def test_refusal_of_a_conflict_without_a_selection_ends_with_the_advice_of_the_planner(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[DEFAULT_BRANCH_LABEL]],
        branch_changes=[[BRANCH_LABEL]],
    )

    plan = build_schema_replay_planner(unresolved_conflict_advice=REBASE_UNRESOLVED_CONFLICT_ADVICE).plan(
        ancestor_schema=sides.base_schema,
        default_branch_schema=sides.default_branch_schema,
        branch_schema=sides.branch_schema,
        default_branch_changes=sides.default_branch_changes,
        branch_changes=sides.branch_changes,
        resolutions=SchemaConflictResolutions(resolutions=(manufacturer_label_conflict(None),)),
    )

    refusal = (
        "The conflict on the property 'label' of the attribute 'manufacturer' of 'TestingDevice' is not resolved. "
        "Resolve this conflict in favor of the branch, in a proposed change or with the ResolveDiffConflict mutation, "
        "or update the schema so that both branches agree. Then rebase the branch again."
    )
    assert [step.refusal for step in plan.refusals] == [refusal, refusal]


def test_schema_changes_with_no_version_are_planned_in_the_order_given_before_a_stored_one(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[],
        branch_changes=[[RENAME_MANUFACTURER_TO_MAKER], [RENAME_MAKER_TO_VENDOR], [REMOVE_WEIGHT]],
    )
    *built, stored = sides.branch_changes
    changes = [*(replace(schema_change, version=None) for schema_change in built), stored]

    steps = build_schema_replay_planner(unresolved_conflict_advice=MERGE_UNRESOLVED_CONFLICT_ADVICE).plan_direction(
        direction=BRANCH_ON_DEFAULT,
        saves_schema=True,
        base_schema=sides.base_schema,
        target_schema=sides.default_branch_schema,
        target_changes=[],
        changes=changes,
        resolutions=NO_CONFLICT,
    )

    assert [step.schema_change for step in steps] == changes
    assert summarize_steps(steps) == [
        applied(RENAME_MANUFACTURER_TO_MAKER),
        applied(RENAME_MAKER_TO_VENDOR),
        applied(REMOVE_WEIGHT),
    ]


def test_causes_of_a_step_that_leaves_out_its_first_operation_name_the_stored_positions(
    equivalence_base_schema: SchemaBranch,
) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[REMOVE_WEIGHT]],
        branch_changes=[[REMOVE_WEIGHT, ASSET_TAG_TEXT, set_device_attribute("part_number", "unique", True)]],
    )

    plan = plan_sides(sides)

    (step,) = plan.branch_on_default
    assert step.operation_positions == (1, 2)
    assert step.candidate is not None
    assert sorted(item_causes(step.candidate.validation), key=lambda item: (item.item_type, item.schema_path)) == [
        ItemCauses(
            item_type=ItemType.MIGRATION,
            name="node.attribute.add",
            schema_path="schema/TestingDevice/asset_tag",
            causes=[stated(1)],
        ),
        ItemCauses(
            item_type=ItemType.MIGRATION,
            name="attribute.unique.update",
            schema_path="schema/TestingDevice/part_number/unique",
            causes=[stated(2)],
        ),
        ItemCauses(
            item_type=ItemType.MIGRATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/TestingDevice/uniqueness_constraints",
            causes=[derived(2)],
        ),
        ItemCauses(
            item_type=ItemType.VALIDATION,
            name="node.attribute.add",
            schema_path="schema/TestingDevice/asset_tag",
            causes=[stated(1)],
        ),
        ItemCauses(
            item_type=ItemType.VALIDATION,
            name="attribute.unique.update",
            schema_path="schema/TestingDevice/part_number/unique",
            causes=[stated(2)],
        ),
        ItemCauses(
            item_type=ItemType.VALIDATION,
            name="node.uniqueness_constraints.update",
            schema_path="schema/TestingDevice/uniqueness_constraints",
            causes=[derived(2)],
        ),
    ]


def test_planning_changes_none_of_the_schemas_it_receives(equivalence_base_schema: SchemaBranch) -> None:
    sides = build_sides(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[ASSET_TAG_TEXT, RENAME_TAG_TO_MARKER, ADD_RACK], [REMOVE_WEIGHT]],
        branch_changes=[
            [ASSET_TAG_NUMBER, LABEL_WEIGHT, ADD_RACK],
            [LABEL_ASSET_TAG, RENAME_ASSET_TAG_TO_TAG],
            [REMOVE_WEIGHT, LABEL_TAG_DESCRIPTION],
        ],
    )
    schemas = [sides.base_schema, sides.default_branch_schema, sides.branch_schema]
    hashes_before = [schema.get_hash() for schema in schemas]
    kinds_before = [schema.to_dict() for schema in schemas]

    plan = plan_sides(sides)

    assert [step.refusal for step in [*plan.default_on_branch, *plan.branch_on_default]] == [None] * 5
    assert [schema.get_hash() for schema in schemas] == hashes_before
    assert [schema.to_dict() for schema in schemas] == kinds_before


@pytest.fixture(scope="module")
def planned_step(equivalence_base_schema: SchemaBranch) -> PlannedStep:
    """The one step that a branch planned for a label change, built once for the module, so no test may change it."""
    sides = build_sides(base_schema=equivalence_base_schema, default_branch_changes=[], branch_changes=[[LABEL_HEIGHT]])
    (step,) = plan_sides(sides).branch_on_default
    return step


def test_planned_step_refuses_a_candidate_together_with_a_refusal(planned_step: PlannedStep) -> None:
    assert planned_step.candidate is not None
    step = planned_step

    with pytest.raises(ValueError, match=r"^A planned step with a refusal holds no candidate$"):
        PlannedStep(
            direction=step.direction,
            schema_change=step.schema_change,
            operations=step.operations,
            operation_positions=step.operation_positions,
            left_out=step.left_out,
            origin_schema=step.origin_schema,
            candidate=step.candidate,
            last_schema=step.last_schema,
            replaced_constraints=step.replaced_constraints,
            refusal="The step cannot be applied.",
            checked=True,
            saves_schema=step.saves_schema,
        )


def test_planned_step_refuses_a_candidate_on_a_step_that_is_not_checked(
    planned_step: PlannedStep,
) -> None:
    assert planned_step.candidate is not None
    step = planned_step

    with pytest.raises(ValueError, match=r"^A planned step that is not checked holds no candidate$"):
        PlannedStep(
            direction=step.direction,
            schema_change=step.schema_change,
            operations=step.operations,
            operation_positions=step.operation_positions,
            left_out=step.left_out,
            origin_schema=step.origin_schema,
            candidate=step.candidate,
            last_schema=step.last_schema,
            replaced_constraints=step.replaced_constraints,
            refusal=None,
            checked=False,
            saves_schema=step.saves_schema,
        )


def test_planned_step_refuses_a_candidate_without_the_schema_that_it_starts_from(
    planned_step: PlannedStep,
) -> None:
    assert planned_step.candidate is not None
    step = planned_step

    with pytest.raises(ValueError, match=r"^A planned step with a candidate holds the schema that it starts from$"):
        PlannedStep(
            direction=step.direction,
            schema_change=step.schema_change,
            operations=step.operations,
            operation_positions=step.operation_positions,
            left_out=step.left_out,
            origin_schema=None,
            candidate=step.candidate,
            last_schema=step.last_schema,
            replaced_constraints=step.replaced_constraints,
            refusal=None,
            checked=True,
            saves_schema=step.saves_schema,
        )
