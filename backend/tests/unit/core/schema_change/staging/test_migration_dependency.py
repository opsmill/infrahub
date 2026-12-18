from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import SchemaChangeMigrationCountUnknownReason, SchemaOperationSection
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.staging.migration_dependency import MigrationCountDependencyDetector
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

    assert len(migrations) == len(case.expected)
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


@dataclass(frozen=True)
class SamePhaseRemovalCase:
    name: str
    removed_kinds: list[str]
    """The removed kinds, in the order their removals run."""
    expected: list[SchemaChangeMigrationCountUnknownReason | None]


SAME_PHASE_REMOVAL_CASES: list[SamePhaseRemovalCase] = [
    SamePhaseRemovalCase(
        name="kind_then_a_generic_it_inherits_from",
        removed_kinds=[TestKind.DEVICE, TestKind.INTERFACE_HOLDER],
        expected=[None, KIND_REMOVED],
    ),
    SamePhaseRemovalCase(
        name="generic_then_a_kind_that_inherits_from_it",
        removed_kinds=[TestKind.INTERFACE, TestKind.VIRTUAL_INTERFACE],
        expected=[None, KIND_REMOVED],
    ),
    SamePhaseRemovalCase(
        name="kinds_that_share_no_generic", removed_kinds=[TestKind.SFP, TestKind.TAG], expected=[None, None]
    ),
]


@pytest.mark.parametrize("case", SAME_PHASE_REMOVAL_CASES, ids=lambda case: case.name)
def test_a_kind_removal_that_selects_nodes_an_earlier_removal_deleted_has_a_reason(
    equivalence_base_schema: SchemaBranch, case: SamePhaseRemovalCase
) -> None:
    migrations = [
        SchemaUpdateMigrationInfo(
            path=SchemaPath(path_type=SchemaPathType.NODE, schema_kind=kind), migration_name="node.remove"
        )
        for kind in case.removed_kinds
    ]

    reasons = MigrationCountDependencyDetector().detect(
        migrations=migrations, previous_schema=equivalence_base_schema, new_schema=equivalence_base_schema
    )

    assert reasons == case.expected


LATER_MIGRATION_NAME = "attribute.unique.update"
"""A migration of the last phase, so it runs after a migration of any other phase on the same attribute."""


@dataclass(frozen=True)
class EarlierWriteCase:
    name: str
    migration_name: str
    expected_reason: SchemaChangeMigrationCountUnknownReason | None
    """The reason of a later migration on the same attribute, which tells what this migration writes that the later
    one selects nodes by; none when it writes nothing that the later one selects by."""

    later_migration_name: str = LATER_MIGRATION_NAME


EARLIER_WRITE_CASES: list[EarlierWriteCase] = [
    EarlierWriteCase(name="node_remove", migration_name="node.remove", expected_reason=KIND_REMOVED),
    EarlierWriteCase(name="node_attribute_add", migration_name="node.attribute.add", expected_reason=None),
    EarlierWriteCase(name="node_attribute_remove", migration_name="node.attribute.remove", expected_reason=None),
    EarlierWriteCase(
        name="node_inherit_from_update",
        migration_name="node.inherit_from.update",
        expected_reason=INHERITANCE_CHANGED,
        later_migration_name="node.name.update",
    ),
    EarlierWriteCase(name="node_name_update", migration_name="node.name.update", expected_reason=KIND_RENAMED),
    EarlierWriteCase(
        name="node_namespace_update", migration_name="node.namespace.update", expected_reason=KIND_RENAMED
    ),
    EarlierWriteCase(name="node_relationship_remove", migration_name="node.relationship.remove", expected_reason=None),
    EarlierWriteCase(
        name="node_uniqueness_constraints_update",
        migration_name="node.uniqueness_constraints.update",
        expected_reason=None,
    ),
    EarlierWriteCase(
        name="attribute_name_update", migration_name="attribute.name.update", expected_reason=ATTRIBUTE_RENAMED
    ),
    EarlierWriteCase(name="attribute_kind_update", migration_name="attribute.kind.update", expected_reason=None),
    EarlierWriteCase(
        name="attribute_optional_update", migration_name="attribute.optional.update", expected_reason=None
    ),
    EarlierWriteCase(
        name="attribute_read_only_update", migration_name="attribute.read_only.update", expected_reason=None
    ),
    EarlierWriteCase(name="attribute_unique_update", migration_name="attribute.unique.update", expected_reason=None),
]
"""Each migration name that maps to a class. A name added to the map needs a case here, and a dependency rule when
its migration writes a kind or an attribute name that a later migration selects nodes by."""


def test_every_migration_name_with_a_class_has_a_case_of_what_it_writes() -> None:
    assert {case.migration_name for case in EARLIER_WRITE_CASES} == {
        name for name, migration_class in MIGRATION_MAP.items() if migration_class is not None
    }


@pytest.mark.parametrize("case", EARLIER_WRITE_CASES, ids=lambda case: case.name)
def test_a_later_migration_on_the_same_attribute_has_the_reason_of_what_the_earlier_one_writes(
    equivalence_base_schema: SchemaBranch, case: EarlierWriteCase
) -> None:
    path = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=TestKind.SFP, field_name="part_number")
    migrations = [
        SchemaUpdateMigrationInfo(path=path, migration_name=case.migration_name),
        SchemaUpdateMigrationInfo(path=path, migration_name=case.later_migration_name),
    ]

    reasons = MigrationCountDependencyDetector().detect(
        migrations=migrations, previous_schema=equivalence_base_schema, new_schema=equivalence_base_schema
    )

    assert reasons == [None, case.expected_reason]
