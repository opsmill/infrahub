"""The schema and the nodes that the matrix tests hold on the default branch before a branch is created."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from infrahub.core.constants import BranchSupportType, RelationshipCardinality, RelationshipDirection
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema.attribute_schema import AttributeSchema
from infrahub.core.schema.node_schema import NodeSchema
from infrahub.core.schema.relationship_schema import RelationshipSchema
from tests.conftest import do_car_person_schema_unregistered

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema import SchemaRoot
    from infrahub.database import InfrahubDatabase

MAIN_SETUP_USER = "main-setup-user"


def car_person_schema_with_manufacturer() -> SchemaRoot:
    """Return the car and person schema with an AGNOSTIC ``TestManufacturer`` peer and a list of tags on the car.

    Extends the standard car_person schema with:
    - ``TestManufacturer`` node (``branch: AGNOSTIC``) with ``name``, ``country``.
    - Optional one-card rel ``TestCar.manufacturer`` -> ``TestManufacturer``.
    - Reverse many-card rel ``TestManufacturer.cars`` -> ``TestCar``.
    """
    schema_root = copy.deepcopy(do_car_person_schema_unregistered())

    test_car = next(n for n in schema_root.nodes if n.name == "Car" and n.namespace == "Test")
    test_car.attributes.append(AttributeSchema(name="tags", kind="List", optional=True))
    test_car.relationships.append(
        RelationshipSchema(
            name="manufacturer",
            peer="TestManufacturer",
            identifier="testcar__manufacturer",
            optional=True,
            cardinality=RelationshipCardinality.ONE,
            direction=RelationshipDirection.OUTBOUND,
        )
    )

    schema_root.nodes.append(
        NodeSchema(
            name="Manufacturer",
            namespace="Test",
            default_filter="name__value",
            display_label="name__value",
            branch=BranchSupportType.AGNOSTIC,
            uniqueness_constraints=[["name__value"]],
            attributes=[
                AttributeSchema(name="name", kind="Text", unique=True),
                AttributeSchema(name="country", kind="Text", optional=True),
            ],
            relationships=[
                RelationshipSchema(
                    name="cars",
                    peer="TestCar",
                    identifier="testcar__manufacturer",
                    cardinality=RelationshipCardinality.MANY,
                    direction=RelationshipDirection.INBOUND,
                ),
            ],
        )
    )
    return schema_root


async def create_manufacturer(*, db: InfrahubDatabase, branch: Branch, name: str) -> Node:
    manufacturer = await Node.init(db=db, schema="TestManufacturer", branch=branch)
    await manufacturer.new(db=db, name=name, country="Japan")
    await manufacturer.save(db=db, user_id=MAIN_SETUP_USER)
    return manufacturer


async def create_car_without_manufacturer(*, db: InfrahubDatabase, branch: Branch, owner: Node) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name="no-manuf", nbr_seats=4, is_electric=False, owner=owner.id)
    await car.save(db=db, user_id=MAIN_SETUP_USER)
    return await NodeManager.get_one(db=db, branch=branch, id=car.id)


async def create_tagged_car(*, db: InfrahubDatabase, branch: Branch, owner: Node) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name="tagged", nbr_seats=4, is_electric=False, owner=owner.id, tags=["alpha", "beta"])
    await car.save(db=db, user_id=MAIN_SETUP_USER)
    return car


async def create_car_with_manufacturer(
    *, db: InfrahubDatabase, branch: Branch, owner: Node, manufacturer: Node
) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(
        db=db, name="with-manuf", nbr_seats=4, is_electric=False, owner=owner.id, manufacturer=manufacturer.id
    )
    await car.save(db=db, user_id=MAIN_SETUP_USER)
    return await NodeManager.get_one(db=db, branch=branch, id=car.id)


async def create_car_with_properties_to_clear(
    *, db: InfrahubDatabase, branch: Branch, owner: Node, driver: Node, source: Node
) -> Node:
    """Create a car whose name, color, owner and driver hold `source` as the source of their value."""
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(
        db=db,
        name="prop-cleared",
        nbr_seats=5,
        is_electric=False,
        owner={"id": owner.id, "_relation__source": source.id},
        driver={"id": driver.id, "_relation__source": source.id},
    )
    car.color.source = source
    car.color.value = "#CCCCCC"
    car.name.source = source
    await car.save(db=db, user_id=MAIN_SETUP_USER)
    return await NodeManager.get_one(db=db, branch=branch, id=car.id)


async def create_car_with_driver(*, db: InfrahubDatabase, branch: Branch, owner: Node, driver: Node) -> Node:
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name="with-driver", nbr_seats=2, is_electric=False, owner=owner.id, driver=driver.id)
    await car.save(db=db, user_id=MAIN_SETUP_USER)
    return await NodeManager.get_one(db=db, branch=branch, id=car.id)
