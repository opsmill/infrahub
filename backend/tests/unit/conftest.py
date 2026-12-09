import os
from collections.abc import AsyncIterator, Generator

import pytest
from neo4j import AsyncGraphDatabase

from infrahub.core import registry
from infrahub.core.constants import (
    BranchSupportType,
    RelationshipCardinality,
    RelationshipDirection,
    RelationshipKind,
)
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.database import InfrahubDatabase
from infrahub.license import service as license_service


@pytest.fixture(autouse=True)
def set_registry_default_branch() -> None:
    registry._default_branch = "main"


@pytest.fixture(autouse=True)
def unreported_license_failures() -> Generator[None]:
    """Start with no license service failure reported and put the records back, so log assertions hold in any order."""
    saved_failures = list(license_service._reported_failure_types)
    saved_answers = list(license_service._reported_answer_types)
    license_service._reported_failure_types.clear()
    license_service._reported_answer_types.clear()
    yield
    license_service._reported_failure_types.clear()
    license_service._reported_failure_types.extend(saved_failures)
    license_service._reported_answer_types.clear()
    license_service._reported_answer_types.extend(saved_answers)


@pytest.fixture
async def unconnected_db() -> AsyncIterator[InfrahubDatabase]:
    """A database whose driver never connects, for code that takes a database but sends it no query."""
    driver = AsyncGraphDatabase.driver("bolt://127.0.0.1:9", auth=("neo4j", "unused"))
    yield InfrahubDatabase(driver=driver)
    await driver.close()


@pytest.fixture
def without_cache_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset every INFRAHUB_CACHE_* variable, so the shell running the tests cannot change what is loaded."""
    for name in [name for name in os.environ if name.startswith("INFRAHUB_CACHE_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def without_broker_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset every INFRAHUB_BROKER_* variable, so the shell running the tests cannot change what is loaded."""
    for name in [name for name in os.environ if name.startswith("INFRAHUB_BROKER_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def car_person_schema_root() -> SchemaRoot:
    car = NodeSchema(
        name="Car",
        namespace="Test",
        default_filter="name__value",
        display_label="{{ name__value }} {{ color__value }}",
        uniqueness_constraints=[["name__value"]],
        branch=BranchSupportType.AWARE,
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="nbr_seats", kind="Number", optional=True),
            AttributeSchema(name="color", kind="Text", default_value="#444444", max_length=7, optional=True),
            AttributeSchema(name="is_electric", kind="Boolean", optional=True),
            AttributeSchema(
                name="transmission",
                kind="Text",
                optional=True,
                enum=["manual", "automatic", "flintstone-feet"],
            ),
        ],
        relationships=[
            RelationshipSchema(
                name="owner",
                label="Commander of Car",
                peer="TestPerson",
                optional=False,
                kind=RelationshipKind.PARENT,
                cardinality=RelationshipCardinality.ONE,
                direction=RelationshipDirection.OUTBOUND,
            ),
            RelationshipSchema(
                name="driver",
                label="Commander of Car",
                peer="TestPerson",
                optional=True,
                cardinality=RelationshipCardinality.ONE,
                identifier="cars_driven__driver",
            ),
        ],
    )
    person = NodeSchema(
        name="Person",
        namespace="Test",
        default_filter="name__value",
        display_label="name__value",
        branch=BranchSupportType.AWARE,
        uniqueness_constraints=[["name__value"]],
        attributes=[
            AttributeSchema(name="name", kind="Text", unique=True),
            AttributeSchema(name="height", kind="Number", optional=True),
        ],
        relationships=[
            RelationshipSchema(
                name="cars",
                peer="TestCar",
                cardinality=RelationshipCardinality.MANY,
                direction=RelationshipDirection.INBOUND,
            ),
            RelationshipSchema(
                name="cars_driven",
                peer="TestCar",
                cardinality=RelationshipCardinality.MANY,
                identifier="cars_driven__driver",
            ),
        ],
    )
    return SchemaRoot(nodes=[car, person])
