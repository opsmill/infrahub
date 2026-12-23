"""Benchmark of the rename of an attribute on a branch that changed the value of the attribute on every node."""

import itertools
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.attribute_name_update import (
    AttributeNameUpdateMigration,
    AttributeNameUpdateMigrationQuery01,
)
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import CHANGED_COLOR, NBR_WARMUP, Fleet

CAR_KIND = "TestCar"


@pytest.fixture(scope="module")
async def recolored_branch(db: InfrahubDatabase, fleet: Fleet) -> Branch:
    """A branch that changed the color of every car of the default branch."""
    branch = await create_branch(db=db, branch_name="recolored")
    cars = await NodeManager.get_many(db=db, ids=fleet.car_ids, branch=branch)
    for car in cars.values():
        car.get_attribute("color").value = CHANGED_COLOR
        await car.save(db=db)
    return branch


def test_attribute_rename_on_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    recolored_branch: Branch,
) -> None:
    """Rename the attribute between two names, so that every round renames it on every car."""
    color_schema = registry.schema.get_node_schema(name=CAR_KIND, branch=recolored_branch).duplicate()
    color_schema.get_attribute(name="color").id = str(uuid4())
    paint_schema = color_schema.duplicate()
    paint_schema.get_attribute(name="color").name = "paint"
    schemas = itertools.cycle([(color_schema, "paint", paint_schema), (paint_schema, "color", color_schema)])

    async def rename() -> int:
        previous_schema, new_name, new_schema = next(schemas)
        migration = AttributeNameUpdateMigration(
            previous_node_schema=previous_schema,
            new_node_schema=new_schema,
            schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=CAR_KIND, field_name=new_name),
        )
        query = await AttributeNameUpdateMigrationQuery01.init(
            db=db, branch=recolored_branch, at=Timestamp(), migration=migration
        )
        await query.execute(db=db)
        return query.get_nbr_migrations_executed()

    assert exec_async(rename) == fleet.car_count

    for _ in range(NBR_WARMUP):
        exec_async(rename)

    aio_benchmark(rename)

    assert exec_async(rename) == fleet.car_count
