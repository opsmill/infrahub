"""Benchmark of the rename of an attribute on a branch that changed the value of the attribute on every node."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from pytest_codspeed import BenchmarkFixture

from infrahub.core.branch import Branch
from infrahub.core.constants import SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.schema.attribute_name_update import (
    AttributeNameUpdateMigration,
    AttributeNameUpdateMigrationQuery01,
)
from infrahub.core.path import SchemaPath
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import CHANGED_COLOR, NBR_WARMUP, Fleet

CAR_KIND = "TestCar"
RENAME_ROUNDS = 10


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
    benchmark: BenchmarkFixture,
    exec_async: Callable[..., Any],
    db: InfrahubDatabase,
    fleet: Fleet,
    recolored_branch: Branch,
) -> None:
    """Rename the attribute on every car, which holds the color of the default branch and the color of the branch.

    A rollback before each round restores both colors, because a renamed attribute holds the color of the branch only.
    """
    previous_schema = registry.schema.get_node_schema(name=CAR_KIND, branch=recolored_branch).duplicate()
    previous_schema.get_attribute(name="color").id = str(uuid4())
    new_schema = previous_schema.duplicate()
    new_schema.get_attribute(name="color").name = "paint"
    migration = AttributeNameUpdateMigration(
        previous_node_schema=previous_schema,
        new_node_schema=new_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind=CAR_KIND, field_name="paint"),
    )
    before_the_renames = Timestamp()

    async def rename() -> int:
        query = await AttributeNameUpdateMigrationQuery01.init(
            db=db, branch=recolored_branch, at=Timestamp(), migration=migration
        )
        await query.execute(db=db)
        return query.get_nbr_migrations_executed()

    def undo_rename() -> None:
        exec_async(
            GraphRollbacker(db=db).rollback,
            target_branch=recolored_branch,
            ats=[before_the_renames],
            scope=RollbackScope.SINCE_TIMESTAMP,
        )

    renamed_cars = benchmark.pedantic(
        lambda: exec_async(rename), setup=undo_rename, rounds=RENAME_ROUNDS, warmup_rounds=NBR_WARMUP
    )

    assert renamed_cars == fleet.car_count
