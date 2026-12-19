"""The migrations of a candidate schema are counted on a branch before any of them runs."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest

from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.impact.migration_counter import MigrationImpactCounter
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError
from tests.component.core.migrations.schema.selection_dataset import (
    BEACON_KIND,
    GADGET_KIND,
    SELECTION_BRANCH_NAME,
    WIDGET_KIND,
    SelectionDataset,
    get_branch,
    load_selection_dataset,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.database import InfrahubDatabase

ATTRIBUTES = SchemaOperationSection.ATTRIBUTES
DEFAULT_BRANCH_NAME = "main"
SESSION_ERROR = "The session could not be opened"

OPERATIONS = [
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_REMOVE, kind=BEACON_KIND, section=ATTRIBUTES, element_name="serial"
    ),
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind=WIDGET_KIND,
        section=ATTRIBUTES,
        element_name="color",
        property_name="kind",
        value="TextArea",
        previous_value="Text",
    ),
    SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=GADGET_KIND,
        section=ATTRIBUTES,
        element_name="size",
        value={"name": "size", "kind": "Text", "optional": True},
    ),
]


@dataclass(frozen=True)
class CountedMigration:
    migration_name: str
    path: str
    kind_counts: tuple[MigrationKindCount, ...]


def widget_color_kind_update(nbr_widgets: int) -> CountedMigration:
    return CountedMigration(
        migration_name="attribute.kind.update",
        path=f"schema/{WIDGET_KIND}/color/kind",
        kind_counts=(
            MigrationKindCount(kind=f"Profile{WIDGET_KIND}", node_count=1, deleted_count=0),
            MigrationKindCount(kind=WIDGET_KIND, node_count=nbr_widgets, deleted_count=0),
            MigrationKindCount(kind=f"Template{WIDGET_KIND}", node_count=1, deleted_count=0),
        ),
    )


GADGET_SIZE_ADD = CountedMigration(
    migration_name="node.attribute.add",
    path=f"schema/{GADGET_KIND}/size",
    kind_counts=(MigrationKindCount(kind=GADGET_KIND, node_count=2, deleted_count=0),),
)
BEACON_SERIAL_REMOVE = CountedMigration(
    migration_name="node.attribute.remove",
    path=f"schema/{BEACON_KIND}/serial",
    kind_counts=(MigrationKindCount(kind=BEACON_KIND, node_count=2, deleted_count=2),),
)


@dataclass(frozen=True)
class BranchCountCase:
    name: str
    branch_name: str
    concurrency: int
    nbr_widgets: int
    """The widgets of the branch that are not deleted, each of which gets its color stored again."""


BRANCH_COUNT_CASES: list[BranchCountCase] = [
    BranchCountCase(name="default_branch_one_at_a_time", branch_name=DEFAULT_BRANCH_NAME, concurrency=1, nbr_widgets=3),
    BranchCountCase(name="default_branch_four_at_once", branch_name=DEFAULT_BRANCH_NAME, concurrency=4, nbr_widgets=3),
    BranchCountCase(name="branch_one_at_a_time", branch_name=SELECTION_BRANCH_NAME, concurrency=1, nbr_widgets=4),
    BranchCountCase(name="branch_four_at_once", branch_name=SELECTION_BRANCH_NAME, concurrency=4, nbr_widgets=4),
]


async def count_vertices_and_edges(db: InfrahubDatabase) -> tuple[int, int]:
    results = await db.execute_query(
        query="""
        MATCH (n)
        WITH count(n) AS nbr_vertices
        OPTIONAL MATCH ()-[e]->()
        RETURN nbr_vertices, count(e) AS nbr_edges
        """,
        name="test_count_vertices_and_edges",
    )
    return results[0]["nbr_vertices"], results[0]["nbr_edges"]


class SessionFailingDatabase:
    """Opens the sessions of the database it was built with, apart from the one at `failing_session`, which raises.

    It counts the sessions that a cancellation ended.
    """

    is_transaction = False

    def __init__(self, *, database: InfrahubDatabase, failing_session: int, error: Exception) -> None:
        self.database = database
        self.failing_session = failing_session
        self.error = error
        self.nbr_sessions = 0
        self.nbr_cancelled_sessions = 0

    @contextlib.asynccontextmanager
    async def start_session(self, read_only: bool = False) -> AsyncGenerator[InfrahubDatabase]:
        self.nbr_sessions += 1
        if self.nbr_sessions == self.failing_session:
            raise self.error
        try:
            async with self.database.start_session(read_only=read_only) as session:
                yield session
        except asyncio.CancelledError:
            self.nbr_cancelled_sessions += 1
            raise


class TestMigrationImpactCounter:
    """Every test counts the same candidate on one data set, which no test changes."""

    @pytest.fixture(scope="class")
    async def dataset(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, node_group_schema_scope_class: None
    ) -> SelectionDataset:
        return await load_selection_dataset(db=db, default_branch=default_branch_scope_class)

    @pytest.fixture(scope="class")
    def candidate(self, default_branch_scope_class: Branch, dataset: SelectionDataset) -> SchemaCandidate:
        """The candidate of a change that removes an attribute, changes the kind of another and adds a third, each on a kind of its own."""
        schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        return build_schema_candidate_builder().from_operations(
            branch_schema=schema, operations=OPERATIONS, default_branch_schema=schema
        )

    @pytest.mark.parametrize("case", BRANCH_COUNT_CASES, ids=lambda case: case.name)
    async def test_each_migration_is_counted_in_the_order_given_without_a_write(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: SelectionDataset,
        candidate: SchemaCandidate,
        case: BranchCountCase,
    ) -> None:
        branch = get_branch(dataset=dataset, default_branch=default_branch_scope_class, branch_name=case.branch_name)
        previous_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        migrations = candidate.validation.migrations
        counter = MigrationImpactCounter(database=db, concurrency=case.concurrency)
        graph_size_before = await count_vertices_and_edges(db=db)

        kind_counts = await counter.count(
            branch=branch,
            previous_schema=previous_schema,
            new_schema=candidate.schema,
            migrations=migrations,
            at=Timestamp(),
        )

        assert [
            CountedMigration(
                migration_name=migration.migration_name, path=migration.path.get_path(), kind_counts=counts
            )
            for migration, counts in zip(migrations, kind_counts, strict=True)
        ] == [BEACON_SERIAL_REMOVE, GADGET_SIZE_ADD, widget_color_kind_update(nbr_widgets=case.nbr_widgets)]
        assert await count_vertices_and_edges(db=db) == graph_size_before
        nbr_vertices, nbr_edges = graph_size_before
        assert nbr_vertices > 0
        assert nbr_edges > 0

    async def test_counts_follow_the_order_of_the_migrations_given(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: SelectionDataset,
        candidate: SchemaCandidate,
    ) -> None:
        previous_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)

        kind_counts = await MigrationImpactCounter(database=db, concurrency=2).count(
            branch=dataset.branch,
            previous_schema=previous_schema,
            new_schema=candidate.schema,
            migrations=list(reversed(candidate.validation.migrations)),
            at=Timestamp(),
        )

        assert kind_counts == [
            widget_color_kind_update(nbr_widgets=4).kind_counts,
            GADGET_SIZE_ADD.kind_counts,
            BEACON_SERIAL_REMOVE.kind_counts,
        ]

    async def test_each_migration_counts_only_the_nodes_in_its_scope(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: SelectionDataset,
        candidate: SchemaCandidate,
    ) -> None:
        previous_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)

        kind_counts = await MigrationImpactCounter(database=db, concurrency=2).count(
            branch=dataset.branch,
            previous_schema=previous_schema,
            new_schema=candidate.schema,
            migrations=candidate.validation.migrations,
            at=Timestamp(),
            scopes=[frozenset({dataset.nodes["b1"].id}), frozenset(), None],
        )

        assert kind_counts == [
            (MigrationKindCount(kind=BEACON_KIND, node_count=1, deleted_count=1),),
            (),
            widget_color_kind_update(nbr_widgets=4).kind_counts,
        ]

    async def test_counter_on_a_transaction_is_refused(self, db: InfrahubDatabase, dataset: SelectionDataset) -> None:
        async with db.start_transaction() as transaction:
            with pytest.raises(
                ValueError, match=r"^The migrations are counted on sessions of their own, not inside a transaction$"
            ):
                MigrationImpactCounter(database=transaction, concurrency=2)

    async def test_counter_that_counts_no_migration_at_a_time_is_refused(self, db: InfrahubDatabase) -> None:
        with pytest.raises(ValueError, match=r"^The migrations are counted at least one at a time, not 0$"):
            MigrationImpactCounter(database=db, concurrency=0)

    async def test_count_that_raises_cancels_the_counts_still_running_and_raises_in_a_group(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        dataset: SelectionDataset,
        candidate: SchemaCandidate,
    ) -> None:
        migrations = candidate.validation.migrations
        error = DatabaseError(message=SESSION_ERROR)
        database = SessionFailingDatabase(database=db, failing_session=len(migrations), error=error)
        counter = MigrationImpactCounter(database=cast("InfrahubDatabase", database), concurrency=len(migrations))
        previous_schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)

        with pytest.raises(ExceptionGroup) as raised:
            await counter.count(
                branch=dataset.branch,
                previous_schema=previous_schema,
                new_schema=candidate.schema,
                migrations=migrations,
                at=Timestamp(),
            )

        assert raised.value.exceptions == (error,)
        assert (database.nbr_sessions, database.nbr_cancelled_sessions) == (3, 2)

    async def test_no_migration_gives_no_count(self, db: InfrahubDatabase, dataset: SelectionDataset) -> None:
        schema = registry.schema.get_schema_branch(name=DEFAULT_BRANCH_NAME)

        kind_counts = await MigrationImpactCounter(database=db, concurrency=4).count(
            branch=dataset.branch, previous_schema=schema, new_schema=schema, migrations=[], at=Timestamp()
        )

        assert kind_counts == []
