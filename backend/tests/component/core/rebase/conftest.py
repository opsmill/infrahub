from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.component.core.rebase.helpers import (
    CarBranch,
    DefaultBranchCars,
    create_car_branch,
    create_default_branch_cars,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


@pytest.fixture(scope="class")
async def default_branch_cars_scope_class(
    db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
) -> DefaultBranchCars:
    """Store the core schema and the car schema in the database once for a class, with two cars on the default branch."""
    return await create_default_branch_cars(db=db, default_branch=default_branch_scope_class)


@pytest.fixture
def car_branch_factory(
    db: InfrahubDatabase, default_branch_scope_class: Branch, default_branch_cars_scope_class: DefaultBranchCars
) -> Callable[[str], Awaitable[CarBranch]]:
    """Return a function that creates a branch with car changes under the name given, in the database of the class."""

    async def create(branch_name: str) -> CarBranch:
        return await create_car_branch(
            db=db,
            default_branch=default_branch_scope_class,
            cars=default_branch_cars_scope_class,
            branch_name=branch_name,
        )

    return create
