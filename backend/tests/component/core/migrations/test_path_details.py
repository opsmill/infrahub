"""The values that a migration reads on a branch to compute display labels and human-friendly ids."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.query.path_details import GetPathDetailsBranchQuery
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_COUNT = 70
"""Neo4j reads the attributes in batches of 128, and two attributes of each car fill more than one."""


async def test_every_attribute_has_its_value_on_the_branch(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> None:
    owner = await create_and_save(db=db, schema="TestPerson", name="John", height=180)
    car_ids = [
        (await create_and_save(db=db, schema="TestCar", name=f"car-{index}", color="#111111", owner=owner)).get_id()
        for index in range(CAR_COUNT)
    ]
    branch = await create_branch(branch_name="renamed", db=db)
    unchanged_index = CAR_COUNT // 2
    unchanged_car_id = car_ids.pop(unchanged_index)
    cars = await NodeManager.get_many(db=db, ids=car_ids, branch=branch)
    for index, car_id in enumerate(car_ids):
        cars[car_id].get_attribute("name").value = f"renamed-{index}"
        cars[car_id].get_attribute("color").value = "#222222"
        await cars[car_id].save(db=db)
    await refresh_planner_statistics(db=db)

    schema_branch = registry.schema.get_schema_branch(name=branch.name)
    schema_paths = [
        schema_branch.get(name="TestCar", duplicate=False).parse_schema_path(path=path, schema=schema_branch)
        for path in ("name__value", "color__value", "owner__name__value")
    ]
    query = await GetPathDetailsBranchQuery.init(
        db=db, branch=branch, schema_kind="TestCar", schema_paths=schema_paths, updates_only=False, offset=0, limit=1000
    )
    await query.execute(db=db)

    assert query.get_result_map(schema_paths) == {
        unchanged_car_id: [f"car-{unchanged_index}", "#111111", "John"],
        **{car_id: [f"renamed-{index}", "#222222", "John"] for index, car_id in enumerate(car_ids)},
    }
