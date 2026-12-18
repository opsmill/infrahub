"""Whether a branch changed a node of some kinds after a time."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.staging.data_change_checker import StagedDataChangeChecker
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import RegistrySchemaReader
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_BEACON, AGNOSTIC_GADGET, BEACON_KIND, GADGET_KIND

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "data-change-branch"
CAR_GENERIC_KIND = "TestCar"
CAR_KIND = "TestElectricCar"
PERSON_KIND = "TestPerson"
ALL_KINDS = [CAR_GENERIC_KIND, CAR_KIND, PERSON_KIND, BEACON_KIND, GADGET_KIND]
MISSING_KIND = "TestMissing"
EDGE_LIMIT_ABOVE_THE_DATA_SET = 1_000


@dataclass(frozen=True)
class DataChanges:
    since: Timestamp
    """After the nodes were created and one car was changed on the branch, and before every other change."""

    since_the_relationship_removal: Timestamp
    """Before `since` and before the default branch removes the owner of a car, which no other change follows on the default branch for a person."""


async def _create(*, db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node


async def _set_attribute(*, db: InfrahubDatabase, branch: Branch, node: Node, name: str, value: str) -> None:
    on_branch = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
    on_branch.get_attribute(name=name).value = value
    await on_branch.save(db=db)


@dataclass(frozen=True)
class CheckCase:
    name: str
    branch_name: str
    kinds: list[str]
    expected: bool


CHECK_CASES: list[CheckCase] = [
    CheckCase(name="branch_reads_the_change_of_a_car", branch_name=BRANCH_NAME, kinds=[CAR_KIND], expected=True),
    CheckCase(
        name="branch_reads_the_change_of_a_car_through_its_generic",
        branch_name=BRANCH_NAME,
        kinds=[CAR_GENERIC_KIND],
        expected=True,
    ),
    CheckCase(name="branch_reads_the_change_of_a_person", branch_name=BRANCH_NAME, kinds=[PERSON_KIND], expected=True),
    CheckCase(
        name="default_branch_reads_its_own_change_of_a_car",
        branch_name=DEFAULT_BRANCH_NAME,
        kinds=[CAR_KIND],
        expected=True,
    ),
    CheckCase(
        name="default_branch_does_not_read_the_changes_of_the_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        kinds=[PERSON_KIND],
        expected=False,
    ),
    CheckCase(
        name="default_branch_reads_the_change_of_the_global_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        kinds=[BEACON_KIND],
        expected=True,
    ),
    CheckCase(
        name="branch_does_not_read_the_change_of_the_default_branch",
        branch_name=BRANCH_NAME,
        kinds=[GADGET_KIND],
        expected=False,
    ),
    CheckCase(
        name="kind_that_the_schema_does_not_hold_has_no_change",
        branch_name=BRANCH_NAME,
        kinds=[MISSING_KIND],
        expected=False,
    ),
    CheckCase(name="no_kind", branch_name=BRANCH_NAME, kinds=[], expected=False),
]


class TestStagedDataChangeChecker:
    """Every test reads one data set, which no test changes."""

    @pytest.fixture(scope="class")
    async def data_changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, generic_car_person_schema_scope_class: None
    ) -> DataChanges:
        """Change cars, a person and a beacon on the branch, and a car and a gadget on the default branch, after `since`.

        On the branch a car gets a color, a car is created, a car is deleted and a car gets an owner, a person gets a
        name, and the beacon, whose kind has no branch of its own, gets a name. The gadget, which only the default
        branch changes, gets a name. Before `since` the branch gave a color to one more car, and the default branch removed the owner of a
        car.
        """
        main = default_branch_scope_class
        registry.schema.register_schema(
            schema=SchemaRoot(nodes=[deepcopy(AGNOSTIC_BEACON), deepcopy(AGNOSTIC_GADGET)]), branch=main.name
        )
        edited = await _create(db=db, branch=main, kind=CAR_KIND, name="edited", color="white")
        deleted = await _create(db=db, branch=main, kind=CAR_KIND, name="deleted", color="white")
        given_an_owner = await _create(db=db, branch=main, kind=CAR_KIND, name="given-an-owner", color="white")
        edited_before = await _create(db=db, branch=main, kind=CAR_KIND, name="edited-before", color="white")
        edited_on_default_branch = await _create(
            db=db, branch=main, kind=CAR_KIND, name="edited-on-default-branch", color="white"
        )
        await _create(db=db, branch=main, kind=CAR_KIND, name="not-changed", color="white")
        renamed_person = await _create(db=db, branch=main, kind=PERSON_KIND, name="renamed")
        new_owner = await _create(db=db, branch=main, kind=PERSON_KIND, name="new-owner")
        first_owner = await _create(db=db, branch=main, kind=PERSON_KIND, name="first-owner")
        owned = await _create(db=db, branch=main, kind=CAR_KIND, name="owned", color="white")
        await owned.get_relationship(name="owner").update(db=db, data=first_owner)
        await owned.save(db=db)
        await _create(db=db, branch=main, kind=PERSON_KIND, name="not-changed")
        beacon = await _create(db=db, branch=main, kind=BEACON_KIND, name="beacon")
        gadget = await _create(db=db, branch=main, kind=GADGET_KIND, name="gadget")
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        await _set_attribute(db=db, branch=branch, node=edited_before, name="color", value="gray")

        since_the_relationship_removal = Timestamp()

        owned_on_main = await NodeManager.get_one(db=db, id=owned.id, branch=main, raise_on_error=True)
        await owned_on_main.get_relationship(name="owner").update(db=db, data=None)
        await owned_on_main.save(db=db)

        since = Timestamp()

        await _set_attribute(db=db, branch=branch, node=edited, name="color", value="red")
        await _create(db=db, branch=branch, kind=CAR_KIND, name="created", color="white")
        deleted_on_branch = await NodeManager.get_one(db=db, id=deleted.id, branch=branch, raise_on_error=True)
        await deleted_on_branch.delete(db=db)
        car_on_branch = await NodeManager.get_one(db=db, id=given_an_owner.id, branch=branch, raise_on_error=True)
        await car_on_branch.get_relationship(name="owner").update(db=db, data=new_owner)
        await car_on_branch.save(db=db)
        await _set_attribute(db=db, branch=branch, node=renamed_person, name="name", value="renamed-on-branch")
        await _set_attribute(db=db, branch=branch, node=beacon, name="name", value="beacon-renamed")
        await _set_attribute(db=db, branch=main, node=edited_on_default_branch, name="color", value="blue")
        await _set_attribute(db=db, branch=main, node=gadget, name="name", value="gadget-renamed")

        return DataChanges(since=since, since_the_relationship_removal=since_the_relationship_removal)

    @pytest.mark.parametrize("case", CHECK_CASES, ids=lambda case: case.name)
    async def test_check_tells_whether_a_node_of_the_kinds_changed_after_the_time(
        self, db: InfrahubDatabase, data_changes: DataChanges, case: CheckCase
    ) -> None:
        checker = StagedDataChangeChecker(
            db=db, schema_reader=RegistrySchemaReader(), edge_limit=EDGE_LIMIT_ABOVE_THE_DATA_SET
        )

        assert (
            await checker.has_changed(branch=case.branch_name, kinds=case.kinds, since=data_changes.since)
            is case.expected
        )

    async def test_nothing_changed_after_the_last_change(self, db: InfrahubDatabase, data_changes: DataChanges) -> None:
        checker = StagedDataChangeChecker(
            db=db, schema_reader=RegistrySchemaReader(), edge_limit=EDGE_LIMIT_ABOVE_THE_DATA_SET
        )

        assert [
            await checker.has_changed(branch=branch_name, kinds=ALL_KINDS, since=Timestamp())
            for branch_name in (BRANCH_NAME, DEFAULT_BRANCH_NAME)
        ] == [False, False]

    async def test_removal_of_a_relationship_on_the_default_branch_is_read_for_both_peers(
        self, db: InfrahubDatabase, data_changes: DataChanges
    ) -> None:
        """The removal ends the edges of the relationship and writes none, and the person has no other change."""
        checker = StagedDataChangeChecker(
            db=db, schema_reader=RegistrySchemaReader(), edge_limit=EDGE_LIMIT_ABOVE_THE_DATA_SET
        )

        assert [
            await checker.has_changed(branch=DEFAULT_BRANCH_NAME, kinds=[PERSON_KIND], since=since)
            for since in (data_changes.since_the_relationship_removal, data_changes.since)
        ] == [True, False]


@dataclass(frozen=True)
class BoundCase:
    name: str
    kinds: list[str]
    edge_limit: int
    expected: bool | None


BOUND_CASES: list[BoundCase] = [
    BoundCase(
        name="only_changes_of_another_kind_beyond_the_limit_are_not_known",
        kinds=[CAR_KIND],
        edge_limit=1,
        expected=None,
    ),
    BoundCase(name="any_change_read_of_the_kinds_is_a_change", kinds=[PERSON_KIND], edge_limit=1, expected=True),
    BoundCase(
        name="every_change_read_and_none_of_the_kinds",
        kinds=[CAR_KIND],
        edge_limit=EDGE_LIMIT_ABOVE_THE_DATA_SET,
        expected=False,
    ),
]


class TestStagedDataChangeCheckerBound:
    """The branch renames two persons after the time, and changes no car."""

    @pytest.fixture(scope="class")
    async def since(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, generic_car_person_schema_scope_class: None
    ) -> Timestamp:
        main = default_branch_scope_class
        persons = [await _create(db=db, branch=main, kind=PERSON_KIND, name=f"person-{index}") for index in range(2)]
        await _create(db=db, branch=main, kind=CAR_KIND, name="car", color="white")
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)

        since = Timestamp()

        for person in persons:
            await _set_attribute(db=db, branch=branch, node=person, name="name", value=f"{person.id}-renamed")
        return since

    @pytest.mark.parametrize("case", BOUND_CASES, ids=lambda case: case.name)
    async def test_check_reads_at_most_the_limit_of_edges_and_is_not_known_when_none_of_them_changed_the_kinds(
        self, db: InfrahubDatabase, since: Timestamp, case: BoundCase
    ) -> None:
        checker = StagedDataChangeChecker(db=db, schema_reader=RegistrySchemaReader(), edge_limit=case.edge_limit)

        assert await checker.has_changed(branch=BRANCH_NAME, kinds=case.kinds, since=since) is case.expected
