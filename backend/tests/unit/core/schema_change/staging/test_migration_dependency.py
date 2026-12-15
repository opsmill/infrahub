from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.attribute_kind_update import AttributeKindUpdateMigration
from infrahub.core.migrations.schema.attribute_name_update import AttributeNameUpdateMigration
from infrahub.core.migrations.schema.attribute_supports_generated_schema import (
    AttributeSupportsGeneratedSchemaMigration,
)
from infrahub.core.migrations.schema.node_attribute_add import NodeAttributeAddMigration
from infrahub.core.migrations.schema.node_attribute_remove import NodeAttributeRemoveMigration
from infrahub.core.migrations.schema.node_kind_update import NodeKindUpdateMigration
from infrahub.core.migrations.schema.node_relationship_remove import NodeRelationshipRemoveMigration
from infrahub.core.migrations.schema.node_remove import NodeRemoveMigration
from infrahub.core.migrations.schema.node_uniqueness_constraints_update import (
    NodeUniquenessConstraintsUpdateMigration,
)
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeMigrationCountUnknownReason, SchemaOperationSection
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.staging.migration_dependency import (
    MigrationCountDependencyDetector,
    _AttributeRename,
    _KindWrite,
)
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import DEVICE_SPARE_SFPS_RELATIONSHIP
from tests.unit.core.schema_change.replay.helpers import (
    add_element,
    remove_element,
    remove_kind,
    rename_element,
    rename_kind,
    set_element_property,
    set_kind_property,
)

if TYPE_CHECKING:
    from infrahub.core.migrations.shared import SchemaMigration
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
RELATIONSHIPS = SchemaOperationSection.RELATIONSHIPS
LABEL_KIND = "TestingLabel"
VIF_KIND = "TestingVif"
BOX_KIND = "TestingBox"
KIND_RENAMED = SchemaChangeMigrationCountUnknownReason.KIND_RENAMED
ATTRIBUTE_RENAMED = SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED
INHERITANCE_CHANGED = SchemaChangeMigrationCountUnknownReason.INHERITANCE_CHANGED
KIND_REMOVED = SchemaChangeMigrationCountUnknownReason.KIND_REMOVED


@dataclass(frozen=True)
class DependencyCase:
    name: str
    operations: list[SchemaOperation]
    expected: dict[str, SchemaChangeMigrationCountUnknownReason | None]
    """The reason of each migration, by its migration name and its path."""


DEPENDENCY_CASES: list[DependencyCase] = [
    DependencyCase(
        name="kind_rename_then_attribute_removal_on_the_renamed_kind",
        operations=[
            rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label"),
            remove_element(kind=LABEL_KIND, section=ATTRIBUTES, name="description"),
        ],
        expected={
            f"node.name.update schema/{LABEL_KIND}/name": None,
            f"node.attribute.remove schema/{LABEL_KIND}/description": KIND_RENAMED,
        },
    ),
    DependencyCase(
        name="attribute_rename_then_kind_update_of_the_renamed_attribute",
        operations=[
            rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
            set_element_property(
                kind=TestKind.SFP, section=ATTRIBUTES, name="part_code", property_name="kind", value="TextArea"
            ),
        ],
        expected={
            f"attribute.name.update schema/{TestKind.SFP}/part_code/name": None,
            f"attribute.kind.update schema/{TestKind.SFP}/part_code/kind": ATTRIBUTE_RENAMED,
        },
    ),
    DependencyCase(
        name="attribute_rename_then_attribute_add_under_the_previous_name",
        operations=[
            rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
            add_element(
                kind=TestKind.SFP,
                section=ATTRIBUTES,
                definition={"name": "part_number", "kind": "Text", "optional": True},
            ),
        ],
        expected={
            f"attribute.name.update schema/{TestKind.SFP}/part_code/name": None,
            f"node.attribute.add schema/{TestKind.SFP}/part_number": ATTRIBUTE_RENAMED,
        },
    ),
    DependencyCase(
        name="inherit_from_update_then_attribute_add_on_the_added_generic",
        operations=[
            set_kind_property(kind=TestKind.TAG, property_name="inherit_from", value=[TestKind.INTERFACE_HOLDER]),
            add_element(
                kind=TestKind.INTERFACE_HOLDER,
                section=ATTRIBUTES,
                definition={"name": "location", "kind": "Text", "optional": True},
            ),
        ],
        expected={
            f"node.inherit_from.update schema/{TestKind.TAG}": None,
            f"node.attribute.add schema/{TestKind.INTERFACE_HOLDER}/location": INHERITANCE_CHANGED,
            f"node.attribute.add schema/{TestKind.TAG}/location": None,
            f"node.attribute.add schema/{TestKind.DEVICE}/location": None,
        },
    ),
    DependencyCase(
        name="inherit_from_update_then_attribute_add_on_the_removed_generic",
        operations=[
            set_kind_property(kind=TestKind.DEVICE, property_name="inherit_from", value=[]),
            add_element(
                kind=TestKind.INTERFACE_HOLDER,
                section=ATTRIBUTES,
                definition={"name": "location", "kind": "Text", "optional": True},
            ),
        ],
        expected={
            f"node.inherit_from.update schema/{TestKind.DEVICE}": None,
            f"node.attribute.add schema/{TestKind.INTERFACE_HOLDER}/location": INHERITANCE_CHANGED,
        },
    ),
    DependencyCase(
        name="kind_removal_then_attribute_removal_on_its_generic",
        operations=[
            remove_kind(kind=TestKind.VIRTUAL_INTERFACE),
            remove_element(kind=TestKind.INTERFACE, section=ATTRIBUTES, name="enabled"),
        ],
        expected={
            f"node.remove schema/{TestKind.VIRTUAL_INTERFACE}": None,
            f"node.attribute.remove schema/{TestKind.INTERFACE}/enabled": KIND_REMOVED,
        },
    ),
    DependencyCase(
        name="kind_removal_then_removal_of_the_relationships_to_it",
        operations=[
            remove_kind(kind=TestKind.SFP),
            remove_element(kind=TestKind.PHYSICAL_INTERFACE, section=RELATIONSHIPS, name="sfp"),
            remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP),
        ],
        expected={
            f"node.remove schema/{TestKind.SFP}": None,
            f"node.relationship.remove schema/{TestKind.DEVICE}/{DEVICE_SPARE_SFPS_RELATIONSHIP}": KIND_REMOVED,
            f"node.relationship.remove schema/{TestKind.PHYSICAL_INTERFACE}/sfp": KIND_REMOVED,
        },
    ),
    DependencyCase(
        name="attribute_rename_then_uniqueness_constraints_update_on_its_kind",
        operations=[
            rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
            set_kind_property(kind=TestKind.SFP, property_name="uniqueness_constraints", value=[["part_code__value"]]),
        ],
        expected={
            f"attribute.name.update schema/{TestKind.SFP}/part_code/name": None,
            f"attribute.unique.update schema/{TestKind.SFP}/part_code/unique": ATTRIBUTE_RENAMED,
            f"node.uniqueness_constraints.update schema/{TestKind.SFP}/uniqueness_constraints": ATTRIBUTE_RENAMED,
        },
    ),
    DependencyCase(
        name="kind_rename_then_attribute_removal_on_a_generic_of_the_renamed_kind",
        operations=[
            rename_kind(kind=TestKind.VIRTUAL_INTERFACE, namespace="Testing", name="Vif"),
            remove_element(kind=TestKind.INTERFACE, section=ATTRIBUTES, name="enabled"),
        ],
        expected={
            f"node.name.update schema/{VIF_KIND}/name": None,
            f"node.attribute.remove schema/{TestKind.INTERFACE}/enabled": KIND_RENAMED,
        },
    ),
    DependencyCase(
        name="kind_rename_then_attribute_add_on_a_generic_of_the_renamed_kind",
        operations=[
            rename_kind(kind=TestKind.DEVICE, namespace="Testing", name="Box"),
            add_element(
                kind=TestKind.INTERFACE_HOLDER,
                section=ATTRIBUTES,
                definition={"name": "location", "kind": "Text", "optional": True},
            ),
        ],
        expected={
            f"node.name.update schema/{BOX_KIND}/name": None,
            f"node.attribute.add schema/{BOX_KIND}/location": KIND_RENAMED,
            f"node.attribute.add schema/{TestKind.INTERFACE_HOLDER}/location": KIND_RENAMED,
        },
    ),
    DependencyCase(
        name="kind_rename_and_inherit_from_update_of_the_same_kind",
        operations=[
            rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label"),
            set_kind_property(kind=LABEL_KIND, property_name="inherit_from", value=[TestKind.INTERFACE_HOLDER]),
        ],
        expected={
            f"node.inherit_from.update schema/{LABEL_KIND}": None,
            f"node.name.update schema/{LABEL_KIND}/name": INHERITANCE_CHANGED,
        },
    ),
    DependencyCase(
        name="migrations_each_alone_on_their_kind_and_attribute",
        operations=[
            rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label"),
            rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="part_number", new_name="part_code"),
            remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="weight"),
            set_element_property(
                kind=TestKind.SFP, section=ATTRIBUTES, name="serial_number", property_name="kind", value="TextArea"
            ),
        ],
        expected={
            f"node.name.update schema/{LABEL_KIND}/name": None,
            f"node.attribute.remove schema/{TestKind.DEVICE}/weight": None,
            f"attribute.name.update schema/{TestKind.SFP}/part_code/name": None,
            f"attribute.kind.update schema/{TestKind.SFP}/serial_number/kind": None,
        },
    ),
]


@pytest.mark.parametrize("case", DEPENDENCY_CASES, ids=lambda case: case.name)
def test_a_migration_that_selects_what_an_earlier_migration_writes_has_a_reason(
    equivalence_base_schema: SchemaBranch, case: DependencyCase
) -> None:
    candidate = build_schema_candidate_builder().from_operations(
        branch_schema=equivalence_base_schema,
        operations=case.operations,
        default_branch_schema=equivalence_base_schema,
    )
    migrations = candidate.validation.migrations

    reasons = MigrationCountDependencyDetector().detect(
        migrations=migrations, previous_schema=equivalence_base_schema, new_schema=candidate.schema
    )

    assert {
        f"{migration.migration_name} {migration.path.get_path()}": reason
        for migration, reason in zip(migrations, reasons, strict=True)
    } == case.expected


def test_no_migration_gives_no_reason(equivalence_base_schema: SchemaBranch) -> None:
    assert (
        MigrationCountDependencyDetector().detect(
            migrations=[], previous_schema=equivalence_base_schema, new_schema=equivalence_base_schema
        )
        == []
    )


class SelectedWrite(StrEnum):
    """What a migration writes that a later migration of the same schema update may select nodes by."""

    KIND = "kind"
    ATTRIBUTE_NAME = "attribute_name"
    NOTHING = "nothing"


MIGRATION_CLASS_WRITES: dict[type[SchemaMigration], SelectedWrite] = {
    NodeRemoveMigration: SelectedWrite.KIND,
    NodeKindUpdateMigration: SelectedWrite.KIND,
    AttributeNameUpdateMigration: SelectedWrite.ATTRIBUTE_NAME,
    NodeAttributeAddMigration: SelectedWrite.NOTHING,
    NodeAttributeRemoveMigration: SelectedWrite.NOTHING,
    NodeRelationshipRemoveMigration: SelectedWrite.NOTHING,
    NodeUniquenessConstraintsUpdateMigration: SelectedWrite.NOTHING,
    AttributeKindUpdateMigration: SelectedWrite.NOTHING,
    AttributeSupportsGeneratedSchemaMigration: SelectedWrite.NOTHING,
}
"""Each class that a migration name maps to. A class added to the map needs a line here, and a dependency rule when
it writes a kind or an attribute name that a later migration selects nodes by."""


def test_every_migration_class_is_listed_with_what_it_writes_that_a_later_migration_selects_by() -> None:
    migration_classes = {migration_class for migration_class in MIGRATION_MAP.values() if migration_class is not None}

    assert migration_classes == set(MIGRATION_CLASS_WRITES)


@pytest.mark.parametrize(
    "migration_name",
    [name for name, migration_class in MIGRATION_MAP.items() if migration_class is not None],
)
def test_dependency_detector_takes_the_write_listed_for_the_class_of_each_migration(
    equivalence_base_schema: SchemaBranch, migration_name: str
) -> None:
    migration_class = MIGRATION_MAP[migration_name]
    assert migration_class is not None
    migration = SchemaUpdateMigrationInfo(
        path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.SFP, field_name="part_number"),
        migration_name=migration_name,
    )

    write = MigrationCountDependencyDetector()._earlier_write(
        migration=migration, previous_schema=equivalence_base_schema, new_schema=equivalence_base_schema
    )

    match write:
        case _KindWrite():
            taken = SelectedWrite.KIND
        case _AttributeRename():
            taken = SelectedWrite.ATTRIBUTE_NAME
        case None:
            taken = SelectedWrite.NOTHING
    assert taken == MIGRATION_CLASS_WRITES[migration_class]
