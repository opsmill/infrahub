"""The nodes of some kinds that a branch changed after a time are counted, up to a number of changed edges read."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import BranchSupportType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, GenericSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema_change.staging.data_change_counter import DataChangeCounts, StagedDataChangeCounter
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "data-change-branch"
VEHICLE_KIND = "ChangeVehicle"
CAR_KIND = "ChangeCar"
OWNER_KIND = "ChangeOwner"
BEACON_KIND = "ChangeBeacon"
ALL_KINDS = [VEHICLE_KIND, CAR_KIND, OWNER_KIND, BEACON_KIND]
SCAN_LIMIT_ABOVE_THE_DATA_SET = 10_000

DATA_CHANGE_SCHEMA = SchemaRoot(
    generics=[
        GenericSchema(
            name="Vehicle",
            namespace="Change",
            branch=BranchSupportType.AWARE,
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        )
    ],
    nodes=[
        NodeSchema(
            name="Car",
            namespace="Change",
            branch=BranchSupportType.AWARE,
            inherit_from=[VEHICLE_KIND],
            attributes=[AttributeSchema(name="color", kind="Text", optional=True)],
            relationships=[
                RelationshipSchema(name="owner", peer=OWNER_KIND, identifier="change_car__owner", optional=True)
            ],
        ),
        NodeSchema(
            name="Owner",
            namespace="Change",
            branch=BranchSupportType.AWARE,
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        ),
        NodeSchema(
            name="Beacon",
            namespace="Change",
            branch=BranchSupportType.AGNOSTIC,
            attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
        ),
    ],
)


@dataclass(frozen=True)
class DataChanges:
    since: Timestamp
    """After the nodes were created and one car was changed on the branch, and before every other change."""


async def _create(db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node


async def _set_attribute(db: InfrahubDatabase, branch: Branch, node: Node, name: str, value: str) -> None:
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
        expected={VEHICLE_KIND: 4, CAR_KIND: 4, OWNER_KIND: 2, BEACON_KIND: 1},
    ),
    CountCase(
        name="default_branch_counts_its_own_changes_and_those_of_the_global_branch",
        branch_name=DEFAULT_BRANCH_NAME,
        kinds=ALL_KINDS,
        expected={VEHICLE_KIND: 1, CAR_KIND: 1, OWNER_KIND: 0, BEACON_KIND: 1},
    ),
    CountCase(
        name="only_the_kinds_named_are_counted",
        branch_name=BRANCH_NAME,
        kinds=[OWNER_KIND],
        expected={OWNER_KIND: 2},
    ),
    CountCase(name="no_kind", branch_name=BRANCH_NAME, kinds=[], expected={}),
]


class TestStagedDataChangeCounter:
    """Every test counts on one data set, which no test changes."""

    @pytest.fixture(scope="class")
    async def data_changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, data_schema_scope_class: None
    ) -> DataChanges:
        """Change four cars, two owners and one beacon on the branch, and one car on the default branch, after `since`.

        On the branch a car gets a color, a car is created, a car is deleted and a car gets an owner, an owner gets
        a name, and the beacon, whose kind has no branch of its own, gets a name. Before `since` the branch gave a
        color to one more car.
        """
        main = default_branch_scope_class
        registry.schema.register_schema(schema=DATA_CHANGE_SCHEMA.duplicate(), branch=main.name)
        edited = await _create(db, main, CAR_KIND, name="edited")
        deleted = await _create(db, main, CAR_KIND, name="deleted")
        given_an_owner = await _create(db, main, CAR_KIND, name="given-an-owner")
        edited_before = await _create(db, main, CAR_KIND, name="edited-before")
        edited_on_default_branch = await _create(db, main, CAR_KIND, name="edited-on-default-branch")
        await _create(db, main, CAR_KIND, name="not-changed")
        renamed_owner = await _create(db, main, OWNER_KIND, name="renamed")
        new_owner = await _create(db, main, OWNER_KIND, name="new-owner")
        await _create(db, main, OWNER_KIND, name="not-changed")
        beacon = await _create(db, main, BEACON_KIND, name="beacon")
        branch = await create_branch(db=db, branch_name=BRANCH_NAME)
        await _set_attribute(db, branch, edited_before, "color", "gray")

        since = Timestamp()

        await _set_attribute(db, branch, edited, "color", "red")
        await _create(db, branch, CAR_KIND, name="created")
        deleted_on_branch = await NodeManager.get_one(db=db, id=deleted.id, branch=branch, raise_on_error=True)
        await deleted_on_branch.delete(db=db)
        car_on_branch = await NodeManager.get_one(db=db, id=given_an_owner.id, branch=branch, raise_on_error=True)
        await car_on_branch.get_relationship(name="owner").update(db=db, data=new_owner)
        await car_on_branch.save(db=db)
        await _set_attribute(db, branch, renamed_owner, "name", "renamed-on-branch")
        await _set_attribute(db, branch, beacon, "name", "beacon-renamed")
        await _set_attribute(db, main, edited_on_default_branch, "color", "blue")
        return DataChanges(since=since)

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
        counter = StagedDataChangeCounter(db=db, scan_limit=1)

        counts = await counter.count(branch=BRANCH_NAME, kinds=ALL_KINDS, since=data_changes.since)

        assert counts.limit_reached is True
        assert sorted(counts.counts) == sorted(ALL_KINDS)
        assert all(counts.counts[kind] <= nbr_changed for kind, nbr_changed in COUNT_CASES[0].expected.items())
        assert sum(counts.counts.values()) < sum(COUNT_CASES[0].expected.values())
