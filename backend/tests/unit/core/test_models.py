from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.constants import SchemaPathType
from infrahub.core.models import SchemaUpdateConstraintInfo, SchemaUpdateMigrationInfo
from infrahub.core.path import SchemaPath

CAR_KIND = "TestingCar"


@dataclass(frozen=True)
class TargetPathTestCase:
    name: str
    item_name: str
    path: SchemaPath
    expected: SchemaPath


TARGET_PATH_TEST_CASES: list[TargetPathTestCase] = [
    TargetPathTestCase(
        name="inherit_from_update_whose_path_names_the_kind_acts_on_inherit_from",
        item_name="node.inherit_from.update",
        path=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.NODE),
        expected=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.NODE, property_name="inherit_from"),
    ),
    TargetPathTestCase(
        name="node_remove_acts_on_the_kind",
        item_name="node.remove",
        path=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.NODE),
        expected=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.NODE),
    ),
    TargetPathTestCase(
        name="attribute_add_acts_on_the_attribute",
        item_name="node.attribute.add",
        path=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.ATTRIBUTE, field_name="color"),
        expected=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.ATTRIBUTE, field_name="color"),
    ),
    TargetPathTestCase(
        name="relationship_remove_acts_on_the_relationship",
        item_name="node.relationship.remove",
        path=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.RELATIONSHIP, field_name="owner"),
        expected=SchemaPath(schema_kind=CAR_KIND, path_type=SchemaPathType.RELATIONSHIP, field_name="owner"),
    ),
    TargetPathTestCase(
        name="property_update_of_an_attribute_acts_on_the_property",
        item_name="attribute.unique.update",
        path=SchemaPath(
            schema_kind=CAR_KIND, path_type=SchemaPathType.ATTRIBUTE, field_name="serial", property_name="unique"
        ),
        expected=SchemaPath(
            schema_kind=CAR_KIND, path_type=SchemaPathType.ATTRIBUTE, field_name="serial", property_name="unique"
        ),
    ),
    TargetPathTestCase(
        name="property_update_of_a_kind_acts_on_the_property",
        item_name="node.uniqueness_constraints.update",
        path=SchemaPath(
            schema_kind=CAR_KIND,
            path_type=SchemaPathType.NODE,
            field_name="uniqueness_constraints",
            property_name="uniqueness_constraints",
        ),
        expected=SchemaPath(
            schema_kind=CAR_KIND,
            path_type=SchemaPathType.NODE,
            field_name="uniqueness_constraints",
            property_name="uniqueness_constraints",
        ),
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TARGET_PATH_TEST_CASES])
def test_target_path_of_a_migration_names_the_value_it_acts_on(test_case: TargetPathTestCase) -> None:
    migration = SchemaUpdateMigrationInfo(migration_name=test_case.item_name, path=test_case.path)

    assert migration.target_path == test_case.expected


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in TARGET_PATH_TEST_CASES])
def test_target_path_of_a_validation_names_the_value_it_acts_on(test_case: TargetPathTestCase) -> None:
    constraint = SchemaUpdateConstraintInfo(constraint_name=test_case.item_name, path=test_case.path)

    assert constraint.target_path == test_case.expected
