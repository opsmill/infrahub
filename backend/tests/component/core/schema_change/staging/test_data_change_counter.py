"""The nodes of some kinds that a branch changed after a time are counted, up to a number of changed edges read."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.staging.data_change_counter import DataChangeCounts, StagedDataChangeCounter
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_BEACON, BEACON_KIND

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "data-change-branch"
CAR_GENERIC_KIND = "TestCar"
CAR_KIND = "TestElectricCar"
PERSON_KIND = "TestPerson"
ALL_KINDS = [CAR_GENERIC_KIND, CAR_KIND, PERSON_KIND, BEACON_KIND]
SCAN_LIMIT_ABOVE_THE_DATA_SET = 10_000


@dataclass(frozen=True)
class DataChanges:
    since: Timestamp
    """After the nodes were created and one car was changed on the branch, and before every other change."""

    since_the_last_renames: Timestamp
    """Before the last two changes, each of which renames one person on the branch."""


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
class CountCase:
    name: str
    branch_name: str
    kinds: list[str]
    expected: dict[str, int]


COUNT_CASES: list[CountCase] = [
    CountCase(
        name="branch_counts_its_changes_and_those_of_the_global_branch_and_not_those_of_the_default_branch",
        branch_name=BRANCH_NAME,
        kinds=ALL_KINDS,
        expected={CAR_GENERIC_KIND: 4, CAR_KIND: 4, PERSON_KIND: 4, BEACON_KIND: 1},
    ),
    CountCase(
        name="default_branch_counts_its_own_changes_and_those_of_the_global_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        kinds=ALL_KINDS,
        expected={CAR_GENERIC_KIND: 1, CAR_KIND: 1, PERSON_KIND: 0, BEACON_KIND: 1},
    ),
    CountCase(
        name="only_the_kinds_named_are_counted",
        branch_name=BRANCH_NAME,
        kinds=[PERSON_KIND],
        expected={PERSON_KIND: 4},
    ),
    CountCase(name="no_kind", branch_name=BRANCH_NAME, kinds=[], expected={}),
]


class TestStagedDataChangeCounter:
    """Every test counts on one data set, which no test changes."""

    @pytest.fixture(scope="class")
    async def data_changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, generic_car_person_schema_scope_class: None
    ) -> DataChanges:
        """Change four cars, four persons and one beacon on the branch, and one car on the default branch, after `since`.

        On the branch a car gets a color, a car is created, a car is deleted and a car gets an owner, three persons
        get a name, and the beacon, whose kind has no branch of its own, gets a name. Before `since` the branch gave
        a color to one more car.
        """
        main = default_branch_scope_class
        registry.schema.register_schema(schema=SchemaRoot(nodes=[deepcopy(AGNOSTIC_BEACON)]), branch=main.name)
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
        renamed_last = [
            await _create(db=db, branch=main, kind=PERSON_KIND, name="renamed-last-1"),
            await _create(db=db, branch=main, kind=PERSON_KIND, name="renamed-last-2"),
        ]
        await _create(db=db, branch=main, kind=PERSON_KIND, name="not-changed")
        beacon = await _create(db=db, branch=main, kind=BEACON_KIND, name="beacon")
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        await _set_attribute(db=db, branch=branch, node=edited_before, name="color", value="gray")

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

        since_the_last_renames = Timestamp()

        for person in renamed_last:
            await _set_attribute(db=db, branch=branch, node=person, name="name", value=f"{person.id}-on-branch")
        return DataChanges(since=since, since_the_last_renames=since_the_last_renames)

    @pytest.mark.parametrize("case", COUNT_CASES, ids=lambda case: case.name)
    async def test_count_returns_the_nodes_of_each_kind_changed_after_the_time(
        self, db: InfrahubDatabase, data_changes: DataChanges, case: CountCase
    ) -> None:
        counter = StagedDataChangeCounter(db=db, scan_limit=SCAN_LIMIT_ABOVE_THE_DATA_SET)

        counts = await counter.count(branch=case.branch_name, kinds=case.kinds, since=data_changes.since)

        assert counts == DataChangeCounts(counts=case.expected, limit_reached=False)

    async def test_count_after_the_last_change_is_zero_for_each_kind(
        self, db: InfrahubDatabase, data_changes: DataChanges
    ) -> None:
        counter = StagedDataChangeCounter(db=db, scan_limit=SCAN_LIMIT_ABOVE_THE_DATA_SET)

        counts = await counter.count(branch=BRANCH_NAME, kinds=ALL_KINDS, since=Timestamp())

        assert counts == DataChangeCounts(counts=dict.fromkeys(ALL_KINDS, 0), limit_reached=False)

    async def test_count_that_reads_fewer_edges_than_were_changed_reports_the_limit_and_a_lower_count(
        self, db: InfrahubDatabase, data_changes: DataChanges
    ) -> None:
        """Every edge changed after the time belongs to one of two persons, so one edge read counts one person."""
        since = data_changes.since_the_last_renames

        every_edge = await StagedDataChangeCounter(db=db, scan_limit=SCAN_LIMIT_ABOVE_THE_DATA_SET).count(
            branch=BRANCH_NAME, kinds=ALL_KINDS, since=since
        )
        one_edge = await StagedDataChangeCounter(db=db, scan_limit=1).count(
            branch=BRANCH_NAME, kinds=ALL_KINDS, since=since
        )

        assert every_edge == DataChangeCounts(
            counts={CAR_GENERIC_KIND: 0, CAR_KIND: 0, PERSON_KIND: 2, BEACON_KIND: 0}, limit_reached=False
        )
        assert one_edge == DataChangeCounts(
            counts={CAR_GENERIC_KIND: 0, CAR_KIND: 0, PERSON_KIND: 1, BEACON_KIND: 0}, limit_reached=True
        )
