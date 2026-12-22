"""Whether the data that a merge reads changed after a pre-merge result was calculated."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import BranchSupportType
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.before_merge.data_change_reader import BeforeMergeDataChangeReader
from infrahub.core.timestamp import Timestamp
from tests.helpers.schema import save_schema
from tests.helpers.schema.agnostic_retirement import AGNOSTIC_BEACON, AGNOSTIC_GADGET, BEACON_KIND
from tests.helpers.schema.tag import TAG

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

SOURCE_BRANCH = "pre-merge-source"
OTHER_BRANCH = "pre-merge-other"
UNCHANGED_BRANCH = "pre-merge-unchanged"
SCHEMA_BRANCH = "pre-merge-schema"
CAR_KIND = "TestElectricCar"
PERSON_KIND = "TestPerson"
LOCAL_KIND = "AgnosticretireLocalgadget"
EDGE_LIMIT_ABOVE_THE_DATA_SET = 1_000


class Since(Enum):
    DEFAULT_BRANCH_CHANGE = auto()
    """Before the default branch removes the owner of a car, which writes no edge."""

    SOURCE_BRANCH_CHANGE = auto()
    """After the change of the default branch and before the source branch changes the color of a car."""

    OTHER_CHANGES = auto()
    """After both changes and before another branch, a branch-agnostic object and branch-local data change."""

    SCHEMA_CHANGE = auto()
    """After every data change and before a branch that changed no data saves a new kind in its schema."""


@dataclass(frozen=True)
class ReadCase:
    name: str
    branch_name: str
    since: Since
    expected: bool | None
    edge_limit: int = EDGE_LIMIT_ABOVE_THE_DATA_SET


READ_CASES = [
    ReadCase(
        name="change_of_the_default_branch_is_read_for_every_branch",
        branch_name=UNCHANGED_BRANCH,
        since=Since.DEFAULT_BRANCH_CHANGE,
        expected=True,
    ),
    ReadCase(
        name="change_of_the_source_branch_is_read",
        branch_name=SOURCE_BRANCH,
        since=Since.SOURCE_BRANCH_CHANGE,
        expected=True,
    ),
    ReadCase(
        name="change_of_another_branch_is_not_read",
        branch_name=UNCHANGED_BRANCH,
        since=Since.SOURCE_BRANCH_CHANGE,
        expected=False,
    ),
    ReadCase(
        name="branch_agnostic_and_branch_local_changes_are_not_read",
        branch_name=SOURCE_BRANCH,
        since=Since.OTHER_CHANGES,
        expected=False,
    ),
    ReadCase(
        name="schema_change_of_the_branch_is_read",
        branch_name=SCHEMA_BRANCH,
        since=Since.SCHEMA_CHANGE,
        expected=True,
    ),
    ReadCase(
        name="not_known_when_more_edges_changed_than_the_limit_and_none_read_counts",
        branch_name=SOURCE_BRANCH,
        since=Since.OTHER_CHANGES,
        expected=None,
        edge_limit=1,
    ),
]


async def _create(*, db: InfrahubDatabase, branch: Branch, kind: str, **values: Any) -> Node:
    node = await Node.init(db=db, schema=kind, branch=branch)
    await node.new(db=db, **values)
    await node.save(db=db)
    return node


async def _set_attribute(*, db: InfrahubDatabase, branch: Branch, node: Node, name: str, value: str) -> None:
    on_branch = await NodeManager.get_one(db=db, id=node.id, branch=branch, raise_on_error=True)
    on_branch.get_attribute(name=name).value = value
    await on_branch.save(db=db)


class TestBeforeMergeDataChangeReader:
    """Every test reads one data set, which no test changes."""

    @pytest.fixture(scope="class")
    async def data_changes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_internal_models_schema_scope_class: SchemaBranch,
        generic_car_person_schema_scope_class: None,
    ) -> dict[Since, Timestamp]:
        main = default_branch_scope_class
        local_gadget = deepcopy(AGNOSTIC_GADGET)
        local_gadget.name = "Localgadget"
        local_gadget.branch = BranchSupportType.LOCAL
        registry.schema.register_schema(
            schema=SchemaRoot(nodes=[deepcopy(AGNOSTIC_BEACON), local_gadget]), branch=main.name
        )
        owner = await _create(db=db, branch=main, kind=PERSON_KIND, name="owner")
        owned = await _create(db=db, branch=main, kind=CAR_KIND, name="owned", color="white")
        await owned.get_relationship(name="owner").update(db=db, data=owner)
        await owned.save(db=db)
        car = await _create(db=db, branch=main, kind=CAR_KIND, name="car", color="white")
        beacon = await _create(db=db, branch=main, kind=BEACON_KIND, name="beacon")
        source = await create_branch(db=db, branch_name=SOURCE_BRANCH)
        other = await create_branch(db=db, branch_name=OTHER_BRANCH)
        await create_branch(db=db, branch_name=UNCHANGED_BRANCH)
        await create_branch(db=db, branch_name=SCHEMA_BRANCH)

        since_the_default_branch_change = Timestamp()
        owned_on_main = await NodeManager.get_one(db=db, id=owned.id, branch=main, raise_on_error=True)
        await owned_on_main.get_relationship(name="owner").update(db=db, data=None)
        await owned_on_main.save(db=db)

        since_the_source_branch_change = Timestamp()
        await _set_attribute(db=db, branch=source, node=car, name="color", value="red")

        since_the_other_changes = Timestamp()
        await _set_attribute(db=db, branch=other, node=car, name="color", value="blue")
        await _set_attribute(db=db, branch=source, node=beacon, name="name", value="beacon-renamed")
        await _create(db=db, branch=source, kind=LOCAL_KIND, name="local")

        since_the_schema_change = Timestamp()
        await save_schema(db=db, schema=SchemaRoot(nodes=[deepcopy(TAG)]), branch_name=SCHEMA_BRANCH)

        return {
            Since.DEFAULT_BRANCH_CHANGE: since_the_default_branch_change,
            Since.SOURCE_BRANCH_CHANGE: since_the_source_branch_change,
            Since.OTHER_CHANGES: since_the_other_changes,
            Since.SCHEMA_CHANGE: since_the_schema_change,
        }

    @pytest.mark.parametrize("case", READ_CASES, ids=lambda case: case.name)
    async def test_read_tells_whether_merged_data_changed_on_the_branch_or_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        data_changes: dict[Since, Timestamp],
        case: ReadCase,
    ) -> None:
        reader = BeforeMergeDataChangeReader(
            db=db, default_branch_name=default_branch_scope_class.name, edge_limit=case.edge_limit
        )

        assert await reader.read(branch=case.branch_name, since=data_changes[case.since]) is case.expected
