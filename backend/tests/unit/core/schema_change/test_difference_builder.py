from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.difference_builder import SchemaDifferenceOperationBuilder
from infrahub.core.schema_change.enums import SchemaOperationNodeType, SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.operation_builder import SchemaOperationBuilder
from infrahub.exceptions import SchemaAttributeRenameChainError, SchemaNameReusedError
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import BASE_NAMESPACE, DEVICE_SPARE_SFPS_RELATIONSHIP, TAG_STATUS_ATTRIBUTE
from tests.unit.core.schema_change.replay.helpers import (
    ATTRIBUTES,
    RELATIONSHIPS,
    add_element,
    add_kind,
    remove_element,
    remove_kind,
    rename_element,
    rename_kind,
    schema_after,
    set_element_property,
    set_kind_property,
    side_schema_changes,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

RACK_KIND = "TestingRack"
LABEL_KIND = "TestingLabel"
OPTIC_KIND = "TestingOptic"

OperationTarget = tuple[SchemaOperationType, str, SchemaOperationSection | None, str | None, str | None]


def _target(operation: SchemaOperation) -> OperationTarget:
    return (
        operation.operation_type,
        operation.kind,
        operation.section,
        operation.element_name,
        operation.property_name,
    )


def _build(*, start_schema: SchemaBranch, end_schema: SchemaBranch) -> list[list[SchemaOperation]]:
    return SchemaDifferenceOperationBuilder(operation_builder=SchemaOperationBuilder()).build(
        start_schema=start_schema, end_schema=end_schema
    )


def _schema_after_loads(*, schema: SchemaBranch, loads: Sequence[Sequence[SchemaOperation]]) -> SchemaBranch:
    """Return the schema after one schema change for each list of operations; `schema` is unchanged."""
    return schema_after(schema=schema, schema_changes=side_schema_changes(loads, first_version=1))


@dataclass(frozen=True)
class DifferenceCase:
    name: str
    loads: list[list[SchemaOperation]]
    """The schema changes that turn the base schema into the second schema, in order."""

    changed_kinds: list[str]
    """The kinds of the namespace of the base schema that differ between the two schemas, or that only one of them has."""

    expected: list[list[OperationTarget]]
    """What each operation of each group acts on."""


DIFFERENCE_CASES: list[DifferenceCase] = [
    DifferenceCase(
        name="added_kind",
        loads=[
            [
                add_kind(
                    kind=RACK_KIND,
                    definition={
                        "name": "Rack",
                        "namespace": "Testing",
                        "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                    },
                )
            ]
        ],
        changed_kinds=[RACK_KIND],
        expected=[[(SchemaOperationType.NODE_ADD, RACK_KIND, None, None, None)]],
    ),
    DifferenceCase(
        name="removed_kind",
        loads=[[remove_kind(kind=TestKind.TAG)]],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.NODE_REMOVE, TestKind.TAG, None, None, None)]],
    ),
    DifferenceCase(
        name="renamed_kind",
        loads=[[rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")]],
        changed_kinds=[LABEL_KIND, TestKind.TAG],
        expected=[[(SchemaOperationType.NODE_RENAME, TestKind.TAG, None, None, None)]],
    ),
    DifferenceCase(
        name="renamed_kind_that_relationships_name",
        loads=[
            [
                rename_kind(kind=TestKind.SFP, namespace="Testing", name="Optic"),
                set_element_property(
                    kind=TestKind.DEVICE,
                    section=RELATIONSHIPS,
                    name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                    property_name="peer",
                    value=OPTIC_KIND,
                ),
                set_element_property(
                    kind=TestKind.PHYSICAL_INTERFACE,
                    section=RELATIONSHIPS,
                    name="sfp",
                    property_name="peer",
                    value=OPTIC_KIND,
                ),
            ]
        ],
        changed_kinds=[TestKind.DEVICE, OPTIC_KIND, TestKind.PHYSICAL_INTERFACE, TestKind.SFP],
        expected=[
            [
                (
                    SchemaOperationType.ELEMENT_PROPERTY,
                    TestKind.DEVICE,
                    RELATIONSHIPS,
                    DEVICE_SPARE_SFPS_RELATIONSHIP,
                    "peer",
                ),
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.PHYSICAL_INTERFACE, RELATIONSHIPS, "sfp", "peer"),
                (SchemaOperationType.NODE_RENAME, TestKind.SFP, None, None, None),
            ]
        ],
    ),
    DifferenceCase(
        name="added_attribute",
        loads=[
            [
                add_element(
                    kind=TestKind.TAG,
                    section=ATTRIBUTES,
                    definition={"name": "color", "kind": "Text", "optional": True},
                )
            ]
        ],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.ELEMENT_ADD, TestKind.TAG, ATTRIBUTES, "color", None)]],
    ),
    DifferenceCase(
        name="added_attribute_of_a_generic_gives_no_operation_on_the_kinds_that_inherit_it",
        loads=[
            [
                add_element(
                    kind=TestKind.INTERFACE,
                    section=ATTRIBUTES,
                    definition={"name": "mtu", "kind": "Number", "optional": True},
                )
            ]
        ],
        changed_kinds=[TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE],
        expected=[[(SchemaOperationType.ELEMENT_ADD, TestKind.INTERFACE, ATTRIBUTES, "mtu", None)]],
    ),
    DifferenceCase(
        name="removed_attribute",
        loads=[[remove_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description")]],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.ELEMENT_REMOVE, TestKind.TAG, ATTRIBUTES, "description", None)]],
    ),
    DifferenceCase(
        name="renamed_attribute",
        loads=[[rename_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description", new_name="details")]],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.ELEMENT_PROPERTY, TestKind.TAG, ATTRIBUTES, "description", "name")]],
    ),
    DifferenceCase(
        name="added_relationship",
        loads=[
            [
                add_element(
                    kind=TestKind.TAG,
                    section=RELATIONSHIPS,
                    definition={
                        "name": "devices",
                        "peer": TestKind.DEVICE,
                        "cardinality": "many",
                        "optional": True,
                    },
                )
            ]
        ],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.ELEMENT_ADD, TestKind.TAG, RELATIONSHIPS, "devices", None)]],
    ),
    DifferenceCase(
        name="removed_relationship",
        loads=[[remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP)]],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [(SchemaOperationType.ELEMENT_REMOVE, TestKind.DEVICE, RELATIONSHIPS, DEVICE_SPARE_SFPS_RELATIONSHIP, None)]
        ],
    ),
    DifferenceCase(
        name="renamed_relationship",
        loads=[
            [
                rename_element(
                    kind=TestKind.DEVICE,
                    section=RELATIONSHIPS,
                    name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                    new_name="backup_sfps",
                )
            ]
        ],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [
                (
                    SchemaOperationType.ELEMENT_PROPERTY,
                    TestKind.DEVICE,
                    RELATIONSHIPS,
                    DEVICE_SPARE_SFPS_RELATIONSHIP,
                    "name",
                )
            ]
        ],
    ),
    DifferenceCase(
        name="changed_properties_of_a_kind_and_of_an_attribute",
        loads=[
            [
                set_kind_property(kind=TestKind.TAG, property_name="label", value="Marker"),
                set_element_property(
                    kind=TestKind.TAG, section=ATTRIBUTES, name="description", property_name="label", value="Notes"
                ),
            ]
        ],
        changed_kinds=[TestKind.TAG],
        expected=[
            [
                (SchemaOperationType.NODE_PROPERTY, TestKind.TAG, None, None, "label"),
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.TAG, ATTRIBUTES, "description", "label"),
            ]
        ],
    ),
    DifferenceCase(
        name="removed_dropdown_choice",
        loads=[
            [
                set_element_property(
                    kind=TestKind.TAG,
                    section=ATTRIBUTES,
                    name=TAG_STATUS_ATTRIBUTE,
                    property_name="choices",
                    value=[{"name": "active", "color": "#2e7d32"}, {"name": "reserved", "color": "#f9a825"}],
                )
            ]
        ],
        changed_kinds=[TestKind.TAG],
        expected=[[(SchemaOperationType.ELEMENT_PROPERTY, TestKind.TAG, ATTRIBUTES, TAG_STATUS_ATTRIBUTE, "choices")]],
    ),
    DifferenceCase(
        name="equal_schemas",
        loads=[],
        changed_kinds=[],
        expected=[],
    ),
    DifferenceCase(
        name="changes_that_a_later_schema_change_undoes",
        loads=[
            [rename_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description", new_name="details")],
            [rename_element(kind=TestKind.TAG, section=ATTRIBUTES, name="details", new_name="description")],
        ],
        changed_kinds=[],
        expected=[],
    ),
    DifferenceCase(
        name="rename_then_change_of_the_kind_of_the_renamed_attribute",
        loads=[
            [rename_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description", new_name="details")],
            [
                set_element_property(
                    kind=TestKind.TAG, section=ATTRIBUTES, name="details", property_name="kind", value="TextArea"
                )
            ],
        ],
        changed_kinds=[TestKind.TAG],
        expected=[
            [(SchemaOperationType.ELEMENT_PROPERTY, TestKind.TAG, ATTRIBUTES, "description", "name")],
            [(SchemaOperationType.ELEMENT_PROPERTY, TestKind.TAG, ATTRIBUTES, "details", "kind")],
        ],
    ),
    DifferenceCase(
        name="renamed_kind_then_added_attribute_names_the_kind_after_the_rename",
        loads=[
            [rename_kind(kind=TestKind.TAG, namespace="Testing", name="Label")],
            [
                add_element(
                    kind=LABEL_KIND, section=ATTRIBUTES, definition={"name": "color", "kind": "Text", "optional": True}
                )
            ],
        ],
        changed_kinds=[LABEL_KIND, TestKind.TAG],
        expected=[
            [(SchemaOperationType.NODE_RENAME, TestKind.TAG, None, None, None)],
            [(SchemaOperationType.ELEMENT_ADD, LABEL_KIND, ATTRIBUTES, "color", None)],
        ],
    ),
    DifferenceCase(
        name="removed_attribute_whose_name_a_renamed_attribute_takes",
        loads=[
            [remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="part_number")],
        ],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [
                (SchemaOperationType.ELEMENT_REMOVE, TestKind.DEVICE, ATTRIBUTES, "part_number", None),
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.DEVICE, ATTRIBUTES, "manufacturer", "name"),
            ]
        ],
    ),
    DifferenceCase(
        name="removed_attribute_that_the_kind_states_before_the_attribute_that_takes_its_name",
        loads=[
            [remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="manufacturer")],
        ],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [
                (SchemaOperationType.ELEMENT_REMOVE, TestKind.DEVICE, ATTRIBUTES, "manufacturer", None),
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.DEVICE, ATTRIBUTES, "part_number", "name"),
            ]
        ],
    ),
    DifferenceCase(
        name="renamed_attribute_that_path_properties_name",
        loads=[[rename_element(kind=TestKind.SFP, section=ATTRIBUTES, name="serial_number", new_name="serial")]],
        changed_kinds=[TestKind.SFP],
        expected=[[(SchemaOperationType.ELEMENT_PROPERTY, TestKind.SFP, ATTRIBUTES, "serial_number", "name")]],
    ),
    DifferenceCase(
        name="removed_attribute_whose_name_a_renamed_relationship_takes",
        loads=[
            [remove_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer")],
            [
                rename_element(
                    kind=TestKind.DEVICE,
                    section=RELATIONSHIPS,
                    name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                    new_name="manufacturer",
                )
            ],
        ],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [
                (SchemaOperationType.ELEMENT_REMOVE, TestKind.DEVICE, ATTRIBUTES, "manufacturer", None),
                (
                    SchemaOperationType.ELEMENT_PROPERTY,
                    TestKind.DEVICE,
                    RELATIONSHIPS,
                    DEVICE_SPARE_SFPS_RELATIONSHIP,
                    "name",
                ),
            ]
        ],
    ),
    DifferenceCase(
        name="removed_relationship_whose_name_a_renamed_attribute_takes",
        loads=[
            [remove_element(kind=TestKind.DEVICE, section=RELATIONSHIPS, name=DEVICE_SPARE_SFPS_RELATIONSHIP)],
            [
                rename_element(
                    kind=TestKind.DEVICE,
                    section=ATTRIBUTES,
                    name="manufacturer",
                    new_name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                )
            ],
        ],
        changed_kinds=[TestKind.DEVICE],
        expected=[
            [
                (
                    SchemaOperationType.ELEMENT_REMOVE,
                    TestKind.DEVICE,
                    RELATIONSHIPS,
                    DEVICE_SPARE_SFPS_RELATIONSHIP,
                    None,
                ),
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.DEVICE, ATTRIBUTES, "manufacturer", "name"),
            ]
        ],
    ),
    DifferenceCase(
        name="removed_attribute_whose_name_a_renamed_attribute_of_a_generic_takes",
        loads=[
            [remove_element(kind=TestKind.PHYSICAL_INTERFACE, section=ATTRIBUTES, name="phys_type")],
            [rename_element(kind=TestKind.INTERFACE, section=ATTRIBUTES, name="enabled", new_name="phys_type")],
        ],
        changed_kinds=[TestKind.INTERFACE, TestKind.PHYSICAL_INTERFACE, TestKind.VIRTUAL_INTERFACE],
        expected=[
            [
                (SchemaOperationType.ELEMENT_PROPERTY, TestKind.INTERFACE, ATTRIBUTES, "enabled", "name"),
                (SchemaOperationType.ELEMENT_REMOVE, TestKind.PHYSICAL_INTERFACE, ATTRIBUTES, "phys_type", None),
            ]
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DIFFERENCE_CASES])
def test_build_returns_groups_of_operations_that_turn_the_first_schema_into_the_second(
    equivalence_base_schema: SchemaBranch, test_case: DifferenceCase
) -> None:
    comparer = SchemaCandidateComparer()
    end_schema = _schema_after_loads(schema=equivalence_base_schema, loads=test_case.loads)
    assert [
        kind
        for kind in comparer.differing_kinds(direct_load_schema=equivalence_base_schema, applied_schema=end_schema)
        if kind.startswith(BASE_NAMESPACE)
    ] == test_case.changed_kinds

    groups = _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert [[_target(operation) for operation in group] for group in groups] == test_case.expected
    rebuilt_schema = _schema_after_loads(schema=equivalence_base_schema, loads=groups)
    assert comparer.differing_kinds(direct_load_schema=end_schema, applied_schema=rebuilt_schema) == []


def test_build_states_an_added_kind_without_the_attributes_that_it_inherits(
    equivalence_base_schema: SchemaBranch,
) -> None:
    end_schema = _schema_after_loads(
        schema=equivalence_base_schema,
        loads=[
            [
                add_kind(
                    kind="TestingLoopback",
                    node_type=SchemaOperationNodeType.NODE,
                    definition={
                        "name": "Loopback",
                        "namespace": "Testing",
                        "inherit_from": [TestKind.INTERFACE],
                        "attributes": [{"name": "address", "kind": "Text"}],
                    },
                )
            ]
        ],
    )

    [[added]] = _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert isinstance(added.value, dict)
    attributes = added.value["attributes"]
    assert isinstance(attributes, list)
    assert [attribute["name"] for attribute in attributes if isinstance(attribute, dict)] == ["address"]


def test_build_gives_no_operation_on_the_id_of_an_attribute_that_a_kind_defines_after_it_inherited_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    end_schema = _with_new_id(
        schema=_schema_after_loads(
            schema=equivalence_base_schema,
            loads=[
                [
                    set_element_property(
                        kind=TestKind.PHYSICAL_INTERFACE,
                        section=ATTRIBUTES,
                        name="enabled",
                        property_name="inherited",
                        value=False,
                    ),
                    set_element_property(
                        kind=TestKind.PHYSICAL_INTERFACE,
                        section=ATTRIBUTES,
                        name="enabled",
                        property_name="label",
                        value="In use",
                    ),
                ]
            ],
        ),
        kind=TestKind.PHYSICAL_INTERFACE,
        attribute_name="enabled",
    )

    groups = _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert [[_target(operation) for operation in group] for group in groups] == [
        [
            (SchemaOperationType.ELEMENT_PROPERTY, TestKind.PHYSICAL_INTERFACE, ATTRIBUTES, "enabled", "inherited"),
            (SchemaOperationType.ELEMENT_PROPERTY, TestKind.PHYSICAL_INTERFACE, ATTRIBUTES, "enabled", "label"),
        ]
    ]


@dataclass(frozen=True)
class RefusedRenamesCase:
    name: str
    loads: list[list[SchemaOperation]]
    kind: str
    """The kind that holds the attributes, which it defines or inherits."""

    expected_attributes: list[str]


REFUSED_RENAMES_CASES: list[RefusedRenamesCase] = [
    RefusedRenamesCase(
        name="swap_of_two_attribute_names",
        loads=[
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="vendor")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="manufacturer")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="vendor", new_name="part_number")],
        ],
        kind=TestKind.DEVICE,
        expected_attributes=["manufacturer", "part_number"],
    ),
    RefusedRenamesCase(
        name="chain_of_two_renames",
        loads=[
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="part_number", new_name="reference")],
            [rename_element(kind=TestKind.DEVICE, section=ATTRIBUTES, name="manufacturer", new_name="part_number")],
        ],
        kind=TestKind.DEVICE,
        expected_attributes=["manufacturer", "part_number", "reference"],
    ),
    RefusedRenamesCase(
        name="rename_of_an_attribute_then_rename_of_an_inherited_one_to_its_name",
        loads=[
            [rename_element(kind=TestKind.PHYSICAL_INTERFACE, section=ATTRIBUTES, name="phys_type", new_name="media")],
            [rename_element(kind=TestKind.INTERFACE, section=ATTRIBUTES, name="enabled", new_name="phys_type")],
        ],
        kind=TestKind.PHYSICAL_INTERFACE,
        expected_attributes=["enabled", "media", "phys_type"],
    ),
    RefusedRenamesCase(
        name="rename_of_an_inherited_attribute_then_rename_of_another_one_to_its_name",
        loads=[
            [rename_element(kind=TestKind.INTERFACE, section=ATTRIBUTES, name="enabled", new_name="active")],
            [
                rename_element(
                    kind=TestKind.PHYSICAL_INTERFACE, section=ATTRIBUTES, name="phys_type", new_name="enabled"
                )
            ],
        ],
        kind=TestKind.PHYSICAL_INTERFACE,
        expected_attributes=["active", "enabled", "phys_type"],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_RENAMES_CASES])
def test_build_refuses_attribute_renames_that_pass_a_name_from_one_attribute_to_another(
    equivalence_base_schema: SchemaBranch, test_case: RefusedRenamesCase
) -> None:
    end_schema = _schema_after_loads(schema=equivalence_base_schema, loads=test_case.loads)
    attributes = ", ".join(test_case.expected_attributes)

    with pytest.raises(
        SchemaAttributeRenameChainError,
        match=(
            rf"^The attributes {attributes} of the kind {test_case.kind} were renamed so that one of them takes the "
            r"name that another one had, which Infrahub cannot apply as one schema change\.$"
        ),
    ) as exc_info:
        _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert exc_info.value.kind == test_case.kind
    assert exc_info.value.attributes == test_case.expected_attributes


def _schema_without_kind(*, schema: SchemaBranch, kind: str) -> SchemaBranch:
    """Return the schema after a load that removes a kind, without the kind, as the database stores it."""
    removed = _schema_after_loads(schema=schema, loads=[[remove_kind(kind=kind)]])
    removed.delete(name=kind)
    return removed


def _with_new_id(*, schema: SchemaBranch, kind: str, attribute_name: str | None = None) -> SchemaBranch:
    """Give a kind, or one of its attributes, the new ID that storing a kind or an attribute added by a load gives it."""
    node = schema.get(name=kind)
    holder = node if attribute_name is None else node.get_attribute(name=attribute_name)
    holder.id = str(uuid4())
    schema.set(name=kind, schema=node)
    return schema


def test_build_removes_an_attribute_before_it_adds_another_attribute_with_its_name(
    equivalence_base_schema: SchemaBranch,
) -> None:
    end_schema = _with_new_id(
        schema=_schema_after_loads(
            schema=equivalence_base_schema,
            loads=[
                [remove_element(kind=TestKind.TAG, section=ATTRIBUTES, name="description")],
                [
                    add_element(
                        kind=TestKind.TAG,
                        section=ATTRIBUTES,
                        definition={"name": "description", "kind": "TextArea", "optional": True},
                    )
                ],
            ],
        ),
        kind=TestKind.TAG,
        attribute_name="description",
    )

    groups = _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert [[_target(operation) for operation in group] for group in groups] == [
        [(SchemaOperationType.ELEMENT_REMOVE, TestKind.TAG, ATTRIBUTES, "description", None)],
        [(SchemaOperationType.ELEMENT_ADD, TestKind.TAG, ATTRIBUTES, "description", None)],
    ]
    rebuilt_schema = _schema_after_loads(schema=equivalence_base_schema, loads=groups)
    assert SchemaCandidateComparer().differing_kinds(direct_load_schema=end_schema, applied_schema=rebuilt_schema) == []


def _kind_renamed_to_a_removed_kind(schema: SchemaBranch) -> SchemaBranch:
    return _schema_after_loads(
        schema=_schema_without_kind(schema=schema, kind=TestKind.TAG),
        loads=[
            [
                rename_kind(kind=TestKind.SFP, namespace="Testing", name="Tag"),
                set_element_property(
                    kind=TestKind.DEVICE,
                    section=RELATIONSHIPS,
                    name=DEVICE_SPARE_SFPS_RELATIONSHIP,
                    property_name="peer",
                    value=TestKind.TAG,
                ),
                set_element_property(
                    kind=TestKind.PHYSICAL_INTERFACE,
                    section=RELATIONSHIPS,
                    name="sfp",
                    property_name="peer",
                    value=TestKind.TAG,
                ),
            ]
        ],
    )


def _kind_added_with_the_name_of_a_removed_kind(schema: SchemaBranch) -> SchemaBranch:
    return _with_new_id(
        schema=_schema_after_loads(
            schema=_schema_without_kind(schema=schema, kind=TestKind.TAG),
            loads=[
                [
                    add_kind(
                        kind=TestKind.TAG,
                        definition={
                            "name": "Tag",
                            "namespace": "Testing",
                            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                        },
                    )
                ]
            ],
        ),
        kind=TestKind.TAG,
    )


@pytest.mark.parametrize(
    "end_schema_of",
    [
        pytest.param(_kind_renamed_to_a_removed_kind, id="renamed_kind"),
        pytest.param(_kind_added_with_the_name_of_a_removed_kind, id="added_kind"),
    ],
)
def test_build_refuses_a_kind_that_takes_the_name_of_a_removed_kind(
    equivalence_base_schema: SchemaBranch, end_schema_of: Callable[[SchemaBranch], SchemaBranch]
) -> None:
    end_schema = end_schema_of(equivalence_base_schema)

    with pytest.raises(
        SchemaNameReusedError,
        match=(
            r"^The schema load frees the kind TestingTag and gives it to another kind, which Infrahub cannot apply in "
            r"one load\. Load the changes in separate steps, so that no load both frees and reuses a kind\.$"
        ),
    ) as exc_info:
        _build(start_schema=equivalence_base_schema, end_schema=end_schema)

    assert exc_info.value.kind == TestKind.TAG
