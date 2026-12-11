"""Shared fixtures and helpers for the diff-and-merge matrix tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest

from infrahub.core import registry
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.data_check_synchronizer import DiffDataCheckSynchronizer
from infrahub.core.diff.merger.merger import DiffMerger
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.dependencies.registry import get_component_registry
from tests.helpers.ownership import OwnerDataset, load_owner_dataset

from ._main_data import (
    car_person_schema_with_manufacturer,
    create_car_with_driver,
    create_car_with_manufacturer,
    create_car_with_properties_to_clear,
    create_car_without_manufacturer,
    create_manufacturer,
    create_tagged_car,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@pytest.fixture
async def diff_repository(db: InfrahubDatabase, default_branch: Branch) -> DiffRepository:
    component_registry = get_component_registry()
    return await component_registry.get_component(DiffRepository, db=db, branch=default_branch)


@pytest.fixture
async def dataset(db: InfrahubDatabase, default_branch: Branch) -> OwnerDataset:
    """The account groups, the tenant, the racks and the device of the owner tests."""
    return await load_owner_dataset(db=db, default_branch=default_branch)


async def get_diff_coordinator(db: InfrahubDatabase, branch: Branch) -> DiffCoordinator:
    component_registry = get_component_registry()
    coordinator = await component_registry.get_component(DiffCoordinator, db=db, branch=branch)
    coordinator.data_check_synchronizer = AsyncMock(spec=DiffDataCheckSynchronizer)
    return coordinator


async def get_diff_merger(db: InfrahubDatabase, branch: Branch) -> DiffMerger:
    component_registry = get_component_registry()
    return await component_registry.get_component(DiffMerger, db=db, branch=branch)


@pytest.fixture(autouse=True)
async def _setup_core_schema(register_core_models_schema: SchemaBranch) -> None:
    """Ensure the core schema is registered for every matrix test."""
    return


@pytest.fixture
async def car_person_schema(
    db: InfrahubDatabase,
    default_branch: Branch,
) -> SchemaBranch:
    """Overrides the shared fixture to add an AGNOSTIC ``TestManufacturer`` peer.

    This lets the matrix exercise aware-to-agnostic relationship add/clear
    without modifying the shared schema used by other test suites.
    """
    return registry.schema.register_schema(schema=car_person_schema_with_manufacturer(), branch=default_branch.name)


@pytest.fixture
async def manufacturer_toyota_main(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> Node:
    """A pre-existing AGNOSTIC manufacturer on main.

    Used as the branch-side peer for aware-to-agnostic relationship add/clear
    scenarios: the matrix test either points a TestCar's ``manufacturer`` at
    this node or clears a pre-existing link to it.
    """
    return await create_manufacturer(db=db, branch=default_branch, name="Toyota")


@pytest.fixture
async def manufacturer_honda_main(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch
) -> Node:
    """A second AGNOSTIC manufacturer, used as the base-side conflict peer for manufacturer rels."""
    return await create_manufacturer(db=db, branch=default_branch, name="Honda")


@pytest.fixture
async def car_no_manufacturer_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    car_person_schema: SchemaBranch,
) -> Node:
    """A TestCar on main with no ``manufacturer`` set; matrix stages a branch-side add."""
    return await create_car_without_manufacturer(db=db, branch=default_branch, owner=person_john_main)


@pytest.fixture
async def car_tagged_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    car_person_schema: SchemaBranch,
) -> Node:
    """A TestCar on main with a pre-existing list-typed ``tags`` value.

    Matrix tests use this to exercise an ``updated_attribute_value`` change
    against a list attribute — complements the scalar case on ``car_accord``.
    """
    return await create_tagged_car(db=db, branch=default_branch, owner=person_john_main)


@pytest.fixture
async def car_with_manufacturer_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    manufacturer_toyota_main: Node,
    car_person_schema: SchemaBranch,
) -> Node:
    """A TestCar on main with ``manufacturer=Toyota`` set; matrix stages a branch-side clear."""
    return await create_car_with_manufacturer(
        db=db, branch=default_branch, owner=person_john_main, manufacturer=manufacturer_toyota_main
    )


@pytest.fixture
async def car_prop_cleared_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    person_alfred_main: Node,
    car_person_schema: SchemaBranch,
) -> Node:
    """A TestCar on main with pre-existing property values that a branch can clear.

    Matrix tests use this to exercise ``cleared_attribute_property`` and
    ``cleared_relationship_property`` — both require the property to be present
    on main before the branch forks.
    """
    return await create_car_with_properties_to_clear(
        db=db, branch=default_branch, owner=person_john_main, driver=person_jane_main, source=person_alfred_main
    )


@pytest.fixture
async def car_driver_main(
    db: InfrahubDatabase,
    default_branch: Branch,
    person_john_main: Node,
    person_jane_main: Node,
    car_person_schema: SchemaBranch,
) -> Node:
    """A TestCar on main with an optional one-relationship (``driver``) set to jane.

    Matrix tests use this to exercise ``cleared_one_relationship`` — clearing
    requires an existing peer.
    """
    return await create_car_with_driver(db=db, branch=default_branch, owner=person_john_main, driver=person_jane_main)
