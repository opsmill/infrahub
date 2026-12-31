"""The update time and user that a branch reads for objects and their attributes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.constants import SYSTEM_USER_ID, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.timestamp import Timestamp
from tests.conftest import do_car_person_schema_unregistered
from tests.helpers.planner_statistics import refresh_planner_statistics

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

# Account ids: they start with a digit, so they sort before the id of the system user.
ALICE = "18f56e51-0000-0000-0000-00000000000a"
BOB = "18f56e51-0000-0000-0000-00000000000b"

START = Timestamp("2026-01-01T00:00:00Z")

CAR_COUNT = 40
"""Neo4j reads the attributes in batches of 128, and the changed attributes of the cars fill more than one."""


def _at(minute: int) -> Timestamp:
    return START.add(minutes=minute)


def _values(name: str, seats: int, color: str, is_electric: bool) -> dict[str, str | int | bool]:
    return {"name": name, "nbr_seats": seats, "color": color, "is_electric": is_electric}


@dataclass(frozen=True)
class ChangedCars:
    branch: Branch
    car_ids: list[str]
    changed_at: list[Timestamp]


class TestUpdateMetadataOnBranch:
    @pytest.fixture(scope="class")
    async def person_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> tuple[str, str]:
        registry.schema.register_schema(
            schema=do_car_person_schema_unregistered(), branch=default_branch_scope_class.name
        )
        ids = []
        for name in ("John", "Jane"):
            person = await Node.init(db=db, schema="TestPerson")
            await person.new(db=db, name=name)
            await person.save(db=db, at=_at(0), user_id=ALICE)
            ids.append(person.get_id())
        return ids[0], ids[1]

    async def _create_car(self, db: InfrahubDatabase, name: str, owner_id: str) -> str:
        values = _values(name=name, seats=4, color="#111111", is_electric=True)
        car = await Node.init(db=db, schema="TestCar")
        await car.new(
            db=db,
            owner=owner_id,
            **{key: {"value": value, "source": owner_id, "owner": owner_id} for key, value in values.items()},
        )
        await car.save(db=db, at=_at(1), user_id=ALICE)
        return car.get_id()

    @pytest.fixture(scope="class")
    async def cars(self, db: InfrahubDatabase, person_ids: tuple[str, str]) -> ChangedCars:
        """Cars that Alice created. Bob changed the value, source and owner of their attributes on a branch."""
        john_id, jane_id = person_ids
        car_ids = [await self._create_car(db=db, name=f"car-{index}", owner_id=john_id) for index in range(CAR_COUNT)]
        branch = await create_branch(branch_name="changed-cars", db=db, at=_at(10).to_string())
        changed_at = [_at(20 + index) for index in range(CAR_COUNT)]
        for index, car_id in enumerate(car_ids):
            car = await NodeManager.get_one(
                db=db, id=car_id, branch=branch, include_metadata=MetadataOptions.LINKED_NODES, raise_on_error=True
            )
            values = _values(name=f"changed-{index}", seats=5, color="#222222", is_electric=False)
            for key, value in values.items():
                attribute = car.get_attribute(key)
                attribute.value = value
                attribute.set_source(jane_id)
                attribute.set_owner(jane_id)
            await car.save(db=db, at=changed_at[index], user_id=BOB)

        await refresh_planner_statistics(db=db)
        return ChangedCars(branch=branch, car_ids=car_ids, changed_at=changed_at)

    async def test_every_attribute_has_its_latest_change(self, db: InfrahubDatabase, cars: ChangedCars) -> None:
        expected = {
            (car_id, key): (value, cars.changed_at[index], BOB)
            for index, car_id in enumerate(cars.car_ids)
            for key, value in _values(name=f"changed-{index}", seats=5, color="#222222", is_electric=False).items()
        }

        objects = await NodeManager.get_many(
            db=db,
            ids=cars.car_ids,
            branch=cars.branch,
            fields=dict.fromkeys(key for _, key in expected),
            include_metadata=MetadataOptions.USER_TIMESTAMPS,
        )

        attributes = {(car_id, key): objects[car_id].get_attribute(key) for car_id, key in expected}
        assert {
            key: (attribute.value, attribute._get_updated_at(), attribute._get_updated_by())
            for key, attribute in attributes.items()
        } == expected

    async def test_user_ranks_above_an_automatic_change_at_the_same_time(
        self, db: InfrahubDatabase, person_ids: tuple[str, str]
    ) -> None:
        """The object shows the user, and a filter on that user finds the object."""
        car_id = await self._create_car(db=db, name="changed-by-two", owner_id=person_ids[0])
        branch = await create_branch(branch_name="changed-by-two", db=db, at=_at(100).to_string())
        for key, value, user_id in (("color", "#333333", BOB), ("nbr_seats", 6, SYSTEM_USER_ID)):
            car = await NodeManager.get_one(db=db, id=car_id, branch=branch, raise_on_error=True)
            car.get_attribute(key).value = value
            await car.save(db=db, at=_at(110), user_id=user_id)

        car = await NodeManager.get_one(
            db=db, id=car_id, branch=branch, include_metadata=MetadataOptions.USER_TIMESTAMPS, raise_on_error=True
        )
        assert (car._get_updated_at(), car._get_updated_by()) == (_at(110), BOB)

        for user_id, expected in ((BOB, [car_id]), (SYSTEM_USER_ID, [])):
            found = await NodeManager.query(
                db=db,
                schema="TestCar",
                branch=branch,
                filters={"ids": [car_id], "node_metadata__updated_by__ids": [user_id]},
            )
            assert [car.get_id() for car in found] == expected

    async def test_user_ranks_above_an_automatic_change_of_the_same_attribute(
        self, db: InfrahubDatabase, person_ids: tuple[str, str]
    ) -> None:
        """Bob changes the value of an attribute, and the system user changes its owner at the same time."""
        john_id, jane_id = person_ids
        car_id = await self._create_car(db=db, name="attribute-changed-by-two", owner_id=john_id)
        branch = await create_branch(branch_name="attribute-changed-by-two", db=db, at=_at(100).to_string())

        car = await NodeManager.get_one(db=db, id=car_id, branch=branch, raise_on_error=True)
        car.get_attribute("color").value = "#333333"
        await car.save(db=db, at=_at(110), user_id=BOB)

        car = await NodeManager.get_one(
            db=db, id=car_id, branch=branch, include_metadata=MetadataOptions.OWNER, raise_on_error=True
        )
        car.get_attribute("color").set_owner(jane_id)
        await car.save(db=db, at=_at(110), user_id=SYSTEM_USER_ID)

        car = await NodeManager.get_one(
            db=db,
            id=car_id,
            branch=branch,
            include_metadata=MetadataOptions.USER_TIMESTAMPS | MetadataOptions.OWNER,
            raise_on_error=True,
        )
        color = car.get_attribute("color")
        assert (color.value, color.owner_id) == ("#333333", jane_id)
        assert (color._get_updated_at(), color._get_updated_by()) == (_at(110), BOB)
