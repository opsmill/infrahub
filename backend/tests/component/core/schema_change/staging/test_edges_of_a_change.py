"""Whether the check for data changes reads each kind of change of a node, on a branch and on the default branch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.ownership.models import HolderKey
from infrahub.core.schema_change.factory import build_staged_data_change_checker
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import RegistrySchemaReader
from tests.helpers.ownership import create_groups, set_owners

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "edges-of-a-change"
CAR_KIND = "TestElectricCar"
PERSON_KIND = "TestPerson"
CREATE = "create"
ATTRIBUTE_UPDATE = "attribute_update"
ATTRIBUTE_SOURCE_CLEAR = "attribute_source_clear"
ATTRIBUTE_OWNER_CLEAR = "attribute_owner_clear"
RELATIONSHIP_ADD = "relationship_add"
RELATIONSHIP_REMOVE = "relationship_remove"
RELATIONSHIP_OWNER_CLEAR = "relationship_owner_clear"
NODE_OWNER_CLEAR = "node_owner_clear"
DELETE = "delete"
PERSON_UPDATE = "person_update"
CHANGES_OF_A_CAR = (
    ATTRIBUTE_UPDATE,
    ATTRIBUTE_SOURCE_CLEAR,
    ATTRIBUTE_OWNER_CLEAR,
    RELATIONSHIP_ADD,
    RELATIONSHIP_REMOVE,
    RELATIONSHIP_OWNER_CLEAR,
    NODE_OWNER_CLEAR,
    DELETE,
)
"""The changes of a car that exists before the branch, one car for each change on each branch."""


@dataclass(frozen=True)
class CheckedChanges:
    changed: dict[tuple[str, str], bool | None]
    """Whether the check after each change reads a change of a car since the start of the change, by the name of its
    branch and the name of the change."""


async def _create(*, db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node


async def _on_branch(db: InfrahubDatabase, branch: Branch, node: Node) -> Node:
    return await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)


@dataclass(frozen=True)
class ChangeCase:
    name: str
    branch_name: str
    change: str
    expected: bool


CHANGE_CASES: list[ChangeCase] = [
    *[
        ChangeCase(name=f"{change}_on_{label}", branch_name=branch_name, change=change, expected=True)
        for branch_name, label in ((BRANCH_NAME, "a_branch"), (DEFAULT_BRANCH_NAME, "the_default_branch"))
        for change in (CREATE, *CHANGES_OF_A_CAR)
    ],
    ChangeCase(name="person_update_on_a_branch", branch_name=BRANCH_NAME, change=PERSON_UPDATE, expected=False),
    ChangeCase(
        name="person_update_on_the_default_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        change=PERSON_UPDATE,
        expected=False,
    ),
]


class TestEdgesOfAChange:
    """Each change runs on its own car, and the check for a change of a car runs right after it."""

    @pytest.fixture(scope="class")
    async def checked_changes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        generic_car_person_schema_scope_class: None,
    ) -> CheckedChanges:
        main = default_branch_scope_class
        owner = await _create(db=db, branch=main, kind=PERSON_KIND, name="owner")
        (group_id,) = (await create_groups(db=db, names=("car-owners",))).values()
        relationship_owners = HolderKey.for_field(
            schema=registry.schema.get(name=CAR_KIND, branch=main, duplicate=False), field_name="owner"
        )
        assert relationship_owners is not None
        people = {
            branch_name: await _create(db=db, branch=main, kind=PERSON_KIND, name=f"{branch_name}-person")
            for branch_name in (BRANCH_NAME, DEFAULT_BRANCH_NAME)
        }
        cars = {
            (branch_name, change): await _create(
                db=db,
                branch=main,
                kind=CAR_KIND,
                name=f"{branch_name}-{change}",
                color={"value": "white", "source": owner.id, "owner": group_id},
                owner=owner.id if change in {RELATIONSHIP_REMOVE, RELATIONSHIP_OWNER_CLEAR} else None,
            )
            for branch_name in (BRANCH_NAME, DEFAULT_BRANCH_NAME)
            for change in CHANGES_OF_A_CAR
        }
        for (_, change), car in cars.items():
            if change == RELATIONSHIP_OWNER_CLEAR:
                await set_owners(db=db, branch=main, node_id=car.id, owner_ids=(group_id,), holder=relationship_owners)
            if change == NODE_OWNER_CLEAR:
                await set_owners(db=db, branch=main, node_id=car.id, owner_ids=(group_id,))
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        checker = build_staged_data_change_checker(db=db, schema_reader=RegistrySchemaReader())

        changed: dict[tuple[str, str], bool | None] = {}
        for changed_branch in (branch, main):

            async def create(node: Node | None, on: Branch = changed_branch) -> None:
                await _create(db=db, branch=on, kind=CAR_KIND, name=f"{on.name}-created", color="white")

            async def update(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                car.get_attribute(name="color").value = "red"
                await car.save(db=db)

            async def clear_source(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                car.get_attribute(name="color").clear_source()
                await car.save(db=db)

            async def clear_owner(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                car.get_attribute(name="color").clear_owner()
                await car.save(db=db)

            async def add_relationship(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.get_relationship(name="owner").update(db=db, data=owner)
                await car.save(db=db)

            async def remove_relationship(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.get_relationship(name="owner").update(db=db, data=None)
                await car.save(db=db)

            async def clear_relationship_owner(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                await set_owners(db=db, branch=on, node_id=node.id, owner_ids=None, holder=relationship_owners)

            async def clear_node_owner(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                await set_owners(db=db, branch=on, node_id=node.id, owner_ids=None)

            async def delete(node: Node | None, on: Branch = changed_branch) -> None:
                assert node is not None
                car = await _on_branch(db=db, branch=on, node=node)
                await car.delete(db=db)

            async def update_person(node: Node | None, on: Branch = changed_branch) -> None:
                person = await _on_branch(db=db, branch=on, node=people[on.name])
                person.get_attribute(name="name").value = f"{on.name}-person-renamed"
                await person.save(db=db)

            changes: dict[str, Callable[[Node | None], Awaitable[None]]] = {
                CREATE: create,
                ATTRIBUTE_UPDATE: update,
                ATTRIBUTE_SOURCE_CLEAR: clear_source,
                ATTRIBUTE_OWNER_CLEAR: clear_owner,
                RELATIONSHIP_ADD: add_relationship,
                RELATIONSHIP_REMOVE: remove_relationship,
                RELATIONSHIP_OWNER_CLEAR: clear_relationship_owner,
                NODE_OWNER_CLEAR: clear_node_owner,
                DELETE: delete,
                PERSON_UPDATE: update_person,
            }
            for change, run in changes.items():
                started = Timestamp()
                await run(cars.get((changed_branch.name, change)))
                changed[changed_branch.name, change] = await checker.has_changed(
                    branch=changed_branch.name, kinds=[CAR_KIND], since=started
                )
        return CheckedChanges(changed=changed)

    @pytest.mark.parametrize("case", CHANGE_CASES, ids=lambda case: case.name)
    async def test_check_after_a_change_reads_it_when_it_changes_a_node_of_the_kinds(
        self, checked_changes: CheckedChanges, case: ChangeCase
    ) -> None:
        assert checked_changes.changed[case.branch_name, case.change] is case.expected
