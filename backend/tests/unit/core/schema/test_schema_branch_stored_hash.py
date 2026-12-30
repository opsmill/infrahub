from __future__ import annotations

from copy import deepcopy

from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    MainSchemaTypes,
    SchemaRoot,
    core_models,
    internal_schema,
)
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.constants import TestKind
from tests.helpers.schema import DEVICE_SCHEMA
from tests.helpers.schema.car import CAR
from tests.helpers.schema.device import INTERFACE


def test_stored_hashes_match_the_content_after_schema_loads() -> None:
    """Processing a schema, then a change of a generic that nodes inherit, leaves every stored schema unchanged.

    The cache also keeps the schemas that no branch uses any more, which a later load can use again.
    """
    cache: dict[str, MainSchemaTypes] = {}
    branch = SchemaBranch(cache=cache, name="test")
    for schema in (SchemaRoot(**internal_schema), SchemaRoot(**core_models), DEVICE_SCHEMA.duplicate()):
        branch.load_schema(schema=schema)
        branch.process()
    changed_interface = INTERFACE.duplicate()
    speeds_without_colors = [DropdownChoice(name="slow"), DropdownChoice(name="fast")]
    changed_interface.attributes.append(
        AttributeSchema(name="speed", kind="Dropdown", choices=speeds_without_colors, optional=True)
    )
    changed_branch = branch.duplicate()
    changed_branch.load_schema(schema=SchemaRoot(generics=[changed_interface]))
    changed_branch.process()

    assert "speed" in changed_branch.get(name=TestKind.PHYSICAL_INTERFACE, duplicate=False).attribute_names
    for schema_branch in (branch, changed_branch):
        schemas = schema_branch.get_all(include_internal=True, duplicate=False)
        assert {kind: schema_branch.get_stored_hash(schema=schema) for kind, schema in schemas.items()} == {
            kind: schema.get_hash() for kind, schema in schemas.items()
        }
    assert {key: schema.get_hash() for key, schema in cache.items()} == {key: key for key in cache}


def test_get_stored_hash_is_none_for_another_object_of_a_stored_kind() -> None:
    branch = SchemaBranch(cache={}, name="test")
    branch.set(name=CAR.kind, schema=deepcopy(CAR))
    other_car = branch.get(name=CAR.kind)
    other_car.description = "Another description"

    assert branch.get_stored_hash(schema=other_car) is None


def test_get_stored_hash_is_none_for_a_kind_that_is_not_stored() -> None:
    assert SchemaBranch(cache={}, name="test").get_stored_hash(schema=CAR) is None
