from dataclasses import dataclass
from typing import Protocol

import pytest

from infrahub.core.constants import RelationshipCardinality, SchemaPathType
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema
from infrahub.core.schema.derivation import SchemaDerivation, SchemaValueRef
from infrahub.core.schema_change.enums import SchemaOperationSection
from infrahub.core.schema_change.field_name_changes import FieldNameChanges

ALPHA_ID = "6f0c3a52-8d1e-4b7a-9c2f-1e5d7a3b9c40"
BETA_ID = "0a9b8c7d-6e5f-4a3b-8c2d-1e0f9a8b7c6d"
GAMMA_ID = "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f"
DELTA_ID = "9e8d7c6b-5a4f-4e3d-9c2b-1a0f9e8d7c6b"
OWNER_ID = "5b6c7d8e-9f0a-4b1c-8d2e-3f4a5b6c7d8e"

WIDGET_KIND = "TestingWidget"


def _node_with_alpha_and_beta() -> NodeSchema:
    return NodeSchema(
        name="Widget",
        namespace="Testing",
        attributes=[
            AttributeSchema(id=ALPHA_ID, name="alpha", kind="Text"),
            AttributeSchema(id=BETA_ID, name="beta", kind="Text"),
        ],
        human_friendly_id=["alpha__value"],
        order_by=["alpha__value"],
    )


def _swap_alpha_and_beta(node: NodeSchema, changes: FieldNameChanges) -> None:
    alpha = node.get_attribute(name="alpha")
    beta = node.get_attribute(name="beta")
    alpha.name = "beta"
    changes.rename(element=alpha, section=SchemaOperationSection.ATTRIBUTES, old_name="alpha", position=0)
    beta.name = "alpha"
    changes.rename(element=beta, section=SchemaOperationSection.ATTRIBUTES, old_name="beta", position=1)


def test_a_path_property_that_no_operation_set_takes_the_names_after_a_swap() -> None:
    node = _node_with_alpha_and_beta()
    changes = FieldNameChanges()
    _swap_alpha_and_beta(node=node, changes=changes)

    changes.rewrite_paths(node=node)

    assert node.human_friendly_id == ["beta__value"]
    assert node.order_by == ["beta__value"]


def test_a_path_property_that_an_operation_set_keeps_the_value_it_was_set_to() -> None:
    node = _node_with_alpha_and_beta()
    changes = FieldNameChanges()
    _swap_alpha_and_beta(node=node, changes=changes)
    node.order_by = ["alpha__value"]
    changes.set_property(property_name="order_by")

    changes.rewrite_paths(node=node)

    assert node.human_friendly_id == ["beta__value"]
    assert node.order_by == ["alpha__value"]


def _widget() -> NodeSchema:
    return NodeSchema(
        name="Widget",
        namespace="Testing",
        attributes=[
            AttributeSchema(id=ALPHA_ID, name="alpha", kind="Text"),
            AttributeSchema(id=BETA_ID, name="beta", kind="Text"),
            AttributeSchema(id=GAMMA_ID, name="gamma", kind="Text"),
            AttributeSchema(id=DELTA_ID, name="delta", kind="Text"),
        ],
        relationships=[
            RelationshipSchema(
                id=OWNER_ID,
                name="owner",
                peer="TestingPerson",
                cardinality=RelationshipCardinality.ONE,
                optional=True,
            ),
        ],
        uniqueness_constraints=[["alpha__value", "owner__name__value"], ["gamma__value"]],
        human_friendly_id=["alpha__value"],
        display_labels=["gamma__value"],
        order_by=["beta__value"],
        default_filter="alpha__value",
    )


def _rename_attribute(node: NodeSchema, changes: FieldNameChanges, old_name: str, new_name: str) -> None:
    attribute = node.get_attribute(name=old_name)
    attribute.name = new_name
    changes.rename(element=attribute, section=SchemaOperationSection.ATTRIBUTES, old_name=old_name, position=0)


def _remove_attribute(node: NodeSchema, changes: FieldNameChanges, name: str) -> None:
    attribute = node.get_attribute(name=name)
    node.attributes = [item for item in node.attributes if item is not attribute]
    changes.remove(element=attribute, section=SchemaOperationSection.ATTRIBUTES)


def _rename_alpha(node: NodeSchema, changes: FieldNameChanges) -> None:
    _rename_attribute(node=node, changes=changes, old_name="alpha", new_name="hostname")


def _remove_gamma(node: NodeSchema, changes: FieldNameChanges) -> None:
    _remove_attribute(node=node, changes=changes, name="gamma")


def _rename_alpha_and_remove_gamma(node: NodeSchema, changes: FieldNameChanges) -> None:
    _rename_alpha(node=node, changes=changes)
    _remove_gamma(node=node, changes=changes)


def _remove_owner(node: NodeSchema, changes: FieldNameChanges) -> None:
    owner = node.get_relationship(name="owner")
    node.relationships = [item for item in node.relationships if item is not owner]
    changes.remove(element=owner, section=SchemaOperationSection.RELATIONSHIPS)


def _rename_owner(node: NodeSchema, changes: FieldNameChanges) -> None:
    owner = node.get_relationship(name="owner")
    owner.name = "manager"
    changes.rename(element=owner, section=SchemaOperationSection.RELATIONSHIPS, old_name="owner", position=0)


def _rename_delta(node: NodeSchema, changes: FieldNameChanges) -> None:
    _rename_attribute(node=node, changes=changes, old_name="delta", new_name="epsilon")


def _rename_alpha_and_set_the_human_friendly_id(node: NodeSchema, changes: FieldNameChanges) -> None:
    _rename_alpha(node=node, changes=changes)
    node.human_friendly_id = ["hostname__value"]
    changes.set_property(property_name="human_friendly_id")


def _rename_delta_beside_a_duplicate_constraint(node: NodeSchema, changes: FieldNameChanges) -> None:
    node.uniqueness_constraints = [["gamma__value"], ["gamma__value"]]
    _rename_delta(node=node, changes=changes)


def _remove_owner_and_rename_gamma(node: NodeSchema, changes: FieldNameChanges) -> None:
    _remove_owner(node=node, changes=changes)
    _rename_attribute(node=node, changes=changes, old_name="gamma", new_name="label")


def _remove_gamma_and_owner_of_two_constraints_that_become_one(node: NodeSchema, changes: FieldNameChanges) -> None:
    node.uniqueness_constraints = [["alpha__value", "gamma__value"], ["alpha__value", "owner__name__value"]]
    _remove_gamma(node=node, changes=changes)
    _remove_owner(node=node, changes=changes)


def _widget_property(property_name: str, entry: str | None = None) -> SchemaValueRef:
    return SchemaValueRef(kind=WIDGET_KIND, path_type=SchemaPathType.NODE, property_name=property_name, entry=entry)


def _renamed_element(path_type: SchemaPathType, name_after: str) -> SchemaValueRef:
    return SchemaValueRef(kind=WIDGET_KIND, path_type=path_type, element_name=name_after, property_name="name")


def _removed_element(path_type: SchemaPathType, name: str) -> SchemaValueRef:
    return SchemaValueRef(kind=WIDGET_KIND, path_type=path_type, element_name=name)


HOSTNAME_RENAMED = _renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="hostname")
LABEL_RENAMED = _renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="label")
GAMMA_REMOVED = _removed_element(path_type=SchemaPathType.ATTRIBUTE, name="gamma")
OWNER_REMOVED = _removed_element(path_type=SchemaPathType.RELATIONSHIP, name="owner")


class FieldNameChange(Protocol):
    def __call__(self, *, node: NodeSchema, changes: FieldNameChanges) -> None: ...


@dataclass(frozen=True)
class RewriteRecordsCase:
    name: str
    change: FieldNameChange
    expected: list[SchemaDerivation]


REWRITE_RECORDS_CASES: list[RewriteRecordsCase] = [
    RewriteRecordsCase(
        name="attribute_renamed",
        change=_rename_alpha,
        expected=[
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="hostname__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="human_friendly_id"), sources=(HOSTNAME_RENAMED,)),
            SchemaDerivation(derived=_widget_property(property_name="default_filter"), sources=(HOSTNAME_RENAMED,)),
        ],
    ),
    RewriteRecordsCase(
        name="attributes_swapped",
        change=_swap_alpha_and_beta,
        expected=[
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="beta"),),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="beta__value,owner__name__value"
                ),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="beta"),),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="human_friendly_id"),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="beta"),),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="order_by"),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="alpha"),),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="default_filter"),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="beta"),),
            ),
        ],
    ),
    RewriteRecordsCase(
        name="attribute_removed",
        change=_remove_gamma,
        expected=[
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="gamma__value"),
                sources=(GAMMA_REMOVED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="display_labels"), sources=(GAMMA_REMOVED,)),
        ],
    ),
    RewriteRecordsCase(
        name="attribute_renamed_and_attribute_removed",
        change=_rename_alpha_and_remove_gamma,
        expected=[
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="gamma__value"),
                sources=(GAMMA_REMOVED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="hostname__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="human_friendly_id"), sources=(HOSTNAME_RENAMED,)),
            SchemaDerivation(derived=_widget_property(property_name="display_labels"), sources=(GAMMA_REMOVED,)),
            SchemaDerivation(derived=_widget_property(property_name="default_filter"), sources=(HOSTNAME_RENAMED,)),
        ],
    ),
    RewriteRecordsCase(
        name="relationship_removed",
        change=_remove_owner,
        expected=[
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="alpha__value"),
                sources=(OWNER_REMOVED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(OWNER_REMOVED,),
            ),
        ],
    ),
    RewriteRecordsCase(
        name="relationship_of_a_constraint_removed_and_attribute_of_another_constraint_renamed",
        change=_remove_owner_and_rename_gamma,
        expected=[
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="alpha__value"),
                sources=(OWNER_REMOVED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(OWNER_REMOVED,),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="gamma__value"),
                sources=(LABEL_RENAMED,),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="label__value"),
                sources=(LABEL_RENAMED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="display_labels"), sources=(LABEL_RENAMED,)),
        ],
    ),
    RewriteRecordsCase(
        name="two_constraints_that_become_one_after_a_removal_in_each",
        change=_remove_gamma_and_owner_of_two_constraints_that_become_one,
        expected=[
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="alpha__value"),
                sources=(GAMMA_REMOVED, OWNER_REMOVED),
            ),
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints", entry="alpha__value,gamma__value"),
                sources=(GAMMA_REMOVED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(OWNER_REMOVED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="display_labels"), sources=(GAMMA_REMOVED,)),
        ],
    ),
    RewriteRecordsCase(
        name="relationship_renamed",
        change=_rename_owner,
        expected=[
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,manager__name__value"
                ),
                sources=(_renamed_element(path_type=SchemaPathType.RELATIONSHIP, name_after="manager"),),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(_renamed_element(path_type=SchemaPathType.RELATIONSHIP, name_after="manager"),),
            ),
        ],
    ),
    RewriteRecordsCase(name="attribute_that_no_path_property_names_renamed", change=_rename_delta, expected=[]),
    RewriteRecordsCase(
        name="path_property_that_an_operation_set",
        change=_rename_alpha_and_set_the_human_friendly_id,
        expected=[
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="alpha__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(
                derived=_widget_property(
                    property_name="uniqueness_constraints", entry="hostname__value,owner__name__value"
                ),
                sources=(HOSTNAME_RENAMED,),
            ),
            SchemaDerivation(derived=_widget_property(property_name="default_filter"), sources=(HOSTNAME_RENAMED,)),
        ],
    ),
    RewriteRecordsCase(
        name="duplicate_constraint_that_names_no_changed_element_removed",
        change=_rename_delta_beside_a_duplicate_constraint,
        expected=[
            SchemaDerivation(
                derived=_widget_property(property_name="uniqueness_constraints"),
                sources=(_renamed_element(path_type=SchemaPathType.ATTRIBUTE, name_after="epsilon"),),
            ),
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REWRITE_RECORDS_CASES])
def test_the_rewrite_returns_one_record_for_each_path_property_that_it_changed(test_case: RewriteRecordsCase) -> None:
    node = _widget()
    changes = FieldNameChanges()
    test_case.change(node=node, changes=changes)

    assert changes.rewrite_paths(node=node) == test_case.expected
