"""The uniqueness checks when they compare more nodes than Neo4j reads in one batch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.basenode_schema import SchemaAttributePath
from infrahub.core.validators.uniqueness.model import (
    NodeUniquenessQueryRequestValued,
    QueryAttributePathValued,
    QueryRelationshipPathValued,
)
from infrahub.core.validators.uniqueness.query import TargetedUniquenessValidationQuery, UniquenessValidationQuery
from tests.helpers.planner_statistics import refresh_planner_statistics

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_COUNT = 141
"""Neo4j reads the cars in batches of 128, and the cars fill more than one."""

SHARED_COLOR = "#111111"


@dataclass(frozen=True)
class Cars:
    """Cars of the default branch that all have the same color, in the order of their creation."""

    ids: list[str]
    owner_id: str
    recolored_branch: Branch
    recolored_pairs: dict[str, str]
    """Each car with a new color on the branch, and the one other car that has the same new color."""


class TestUniquenessOfManyNodes:
    async def _create_car(self, db: InfrahubDatabase, name: str, owner_id: str, branch: Branch | None = None) -> str:
        car = await Node.init(db=db, schema="TestCar", branch=branch)
        await car.new(db=db, name=name, nbr_seats=4, color=SHARED_COLOR, is_electric=True, owner=owner_id)
        await car.save(db=db)
        return car.get_id()

    async def _conflicting_ids(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        paths: list[QueryAttributePathValued | QueryRelationshipPathValued],
    ) -> list[str]:
        query = await UniquenessValidationQuery.init(
            db=db,
            branch=branch,
            query_request=NodeUniquenessQueryRequestValued(kind="TestCar", unique_valued_paths=paths),
        )
        await query.execute(db=db)
        return sorted(node_id for node_id, _ in query.get_violation_nodes())

    @pytest.fixture(scope="class")
    async def cars(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, car_person_schema_scope_class: SchemaBranch
    ) -> Cars:
        owner = await Node.init(db=db, schema="TestPerson")
        await owner.new(db=db, name="John", height=180)
        await owner.save(db=db)

        other_branch = await create_branch(branch_name="other", db=db)
        await self._create_car(db=db, name="only-on-the-other-branch", owner_id=owner.get_id(), branch=other_branch)
        ids = [
            await self._create_car(db=db, name=f"car-{index}", owner_id=owner.get_id()) for index in range(CAR_COUNT)
        ]

        recolored_branch = await create_branch(branch_name="recolored", db=db)
        cars = await NodeManager.get_many(db=db, ids=ids[1:], branch=recolored_branch)
        recolored_pairs: dict[str, str] = {}
        for pair, (first, second) in enumerate(zip(ids[1::2], ids[2::2], strict=True)):
            recolored_pairs |= {first: second, second: first}
            for car_id in (first, second):
                cars[car_id].get_attribute("color").value = f"#2222{pair:02d}"
                await cars[car_id].save(db=db)

        await refresh_planner_statistics(db=db)
        return Cars(
            ids=ids, owner_id=owner.get_id(), recolored_branch=recolored_branch, recolored_pairs=recolored_pairs
        )

    async def test_finds_every_node_with_the_value(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, cars: Cars
    ) -> None:
        color = QueryAttributePathValued(attribute_name="color", value=SHARED_COLOR)

        assert await self._conflicting_ids(db=db, branch=default_branch_scope_class, paths=[color]) == sorted(cars.ids)

    async def test_finds_every_node_with_the_peer_and_the_value(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, cars: Cars
    ) -> None:
        car_schema = registry.schema.get("TestCar", branch=default_branch_scope_class)
        owner = QueryRelationshipPathValued(
            relationship_schema=car_schema.get_relationship("owner"),
            peer_id=cars.owner_id,
            attribute_name=None,
            attribute_value=None,
        )
        color = QueryAttributePathValued(attribute_name="color", value=SHARED_COLOR)

        assert await self._conflicting_ids(db=db, branch=default_branch_scope_class, paths=[owner, color]) == sorted(
            cars.ids
        )

    @pytest.mark.parametrize("fields", [["color"], ["owner", "color"]], ids=["attribute", "relationship-and-attribute"])
    async def test_checks_every_changed_node(self, db: InfrahubDatabase, cars: Cars, fields: list[str]) -> None:
        car_schema = registry.schema.get("TestCar", branch=cars.recolored_branch)
        query = await TargetedUniquenessValidationQuery.init(
            db=db,
            branch=cars.recolored_branch,
            kind="TestCar",
            constraint_elements=[
                SchemaAttributePath(attribute_schema=car_schema.get_attribute(field))
                if field in car_schema.attribute_names
                else SchemaAttributePath(relationship_schema=car_schema.get_relationship(field))
                for field in fields
            ],
            node_uuids=cars.ids,
        )
        await query.execute(db=db)

        assert {violation.changed_uuid: violation.partner_uuids for violation in query.get_data()} == {
            car_id: (partner_id,) for car_id, partner_id in cars.recolored_pairs.items()
        }
