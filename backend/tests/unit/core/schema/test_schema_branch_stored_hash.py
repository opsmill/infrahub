from __future__ import annotations

from copy import deepcopy

import pytest

from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.schema_branch import SchemaBranch
from tests.helpers.schema.car import CAR
from tests.helpers.schema.device import INTERFACE
from tests.helpers.schema.manufacturer import MANUFACTURER
from tests.helpers.schema.person import PERSON


def _schema_branch() -> SchemaBranch:
    branch = SchemaBranch(cache={}, name="test")
    for schema in (deepcopy(CAR), deepcopy(INTERFACE)):
        branch.set(name=schema.kind, schema=schema)
    branch.manage_profile_schemas()
    return branch


@pytest.mark.parametrize("kind", ["TestingCar", "TestingInterface", "ProfileTestingCar"])
def test_get_stored_hash(kind: str) -> None:
    branch = _schema_branch()
    schema = branch.get(name=kind, duplicate=False)

    assert branch.get_stored_hash(schema=schema) == schema.get_hash()


def test_get_stored_hash_is_none_for_another_object_of_a_stored_kind() -> None:
    branch = _schema_branch()
    other_car = branch.get(name="TestingCar")
    other_car.description = "Another description"

    assert branch.get_stored_hash(schema=other_car) is None


def test_get_stored_hash_is_none_for_a_kind_that_is_not_stored() -> None:
    assert SchemaBranch(cache={}, name="test").get_stored_hash(schema=CAR) is None


def test_get_stored_hash_after_a_schema_changed() -> None:
    branch = _schema_branch()
    changed_car = branch.get(name="TestingCar")
    previous_hash = branch.nodes["TestingCar"]
    changed_car.description = "Another description"
    branch.set(name="TestingCar", schema=changed_car)

    assert branch.get_stored_hash(schema=changed_car) == changed_car.get_hash() != previous_hash


def test_processing_a_schema_leaves_no_object_changed_after_it_was_stored() -> None:
    branch = SchemaBranch(cache={}, name="test")
    for schema in (
        SchemaRoot(**internal_schema),
        SchemaRoot(**core_models),
        SchemaRoot(nodes=[CAR, PERSON, MANUFACTURER]),
    ):
        branch.load_schema(schema=schema)
        branch.process()

    schemas = branch.get_all(include_internal=True, duplicate=False)
    assert {kind: branch.get_stored_hash(schema=schema) for kind, schema in schemas.items()} == {
        kind: schema.get_hash() for kind, schema in schemas.items()
    }
