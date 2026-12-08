from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeEdgeType,
    SchemaChangeMigrationStatus,
    SchemaChangeRecordLabel,
    SchemaChangeStatus,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader, build_schema_change_repository
from infrahub.core.schema_change.history_reader import SchemaOperationKey
from tests.helpers.schema_change import (
    SEEDED_FAILURE_ERROR,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChangeHistory,
    attribute_migration,
    derived_cause,
    seed_application,
    seed_schema_change_history,
    seeded_operation_value,
    stated_cause,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.history_reader import (
        SchemaChangeApplicationPage,
        SchemaChangeHistoryPage,
        SchemaChangeMigrationPage,
        SchemaOperationMigrationPage,
    )
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

MAIN = "main"
BRANCH_WITH_CHANGES = "branch-with-changes"
BRANCH_WITH_RUNNING_CHANGE = "branch-with-running-change"
NBR_OPERATIONS = 7
OPERATIONS_PAGE_SIZE = 3
OPERATION_MIGRATIONS_PAGE_SIZE = 4
MIGRATION_ERROR = "The migration found an attribute it cannot convert"
UNKNOWN_SCHEMA_CHANGE_ID = "3f9c2b1e-6d4a-4c8f-9e7b-0a5d1c2e3f40"


def _ids(page: SchemaChangeHistoryPage) -> list[str]:
    return [str(entry.schema_change.uuid) for entry in page.entries]


def _describe_links(page: SchemaOperationMigrationPage) -> tuple[int, list[tuple[str | None, str, int, str, str]]]:
    return page.count, [
        (
            link.migration.field_name,
            link.migration.migration_name,
            link.migration.position,
            link.migration.status.value,
            link.cause.value,
        )
        for link in page.links
    ]


@pytest.fixture(scope="class")
async def seeded_history(db: InfrahubDatabase, empty_database_scope_class: None) -> SeededSchemaChangeHistory:
    main_history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=MAIN,
                changes=[
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.FAILED,
                    SchemaChangeStatus.APPLIED,
                    SchemaChangeStatus.RUNNING,
                    SchemaChangeStatus.APPLIED,
                ],
                nbr_operations=NBR_OPERATIONS,
                migrations=[
                    MigrationSeed(
                        migration=attribute_migration(causes=[stated_cause(position=0)]),
                        status=SchemaChangeMigrationStatus.APPLIED,
                        nbr_migrations_executed=0,
                    ),
                    MigrationSeed(
                        migration=attribute_migration(
                            migration_name="attribute.kind.update",
                            field_name="name",
                            causes=[derived_cause(position=0), stated_cause(position=2)],
                        ),
                        status=SchemaChangeMigrationStatus.FAILED,
                        errors=(MIGRATION_ERROR,),
                    ),
                    MigrationSeed(
                        migration=attribute_migration(field_name="description", causes=[stated_cause(position=0)])
                    ),
                ],
            )
        ],
    )
    last_main_change = main_history.applied_on_branch(MAIN)[-1]
    branch_history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_WITH_CHANGES,
                changes=[SchemaChangeStatus.FAILED, SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
                first_version=4,
                first_parent_id=last_main_change.id,
            ),
            BranchHistorySeed(
                branch=BRANCH_WITH_RUNNING_CHANGE, changes=[SchemaChangeStatus.RUNNING], nbr_operations=NBR_OPERATIONS
            ),
        ],
    )
    return SeededSchemaChangeHistory(schema_changes=main_history.schema_changes + branch_history.schema_changes)


@dataclass(frozen=True)
class LaterApplications:
    """Two more applications of the first schema change of main, created in the reverse order of their `at`."""

    first_id: str
    first_at: Timestamp
    second_id: str
    second_at: Timestamp


@pytest.fixture(scope="class")
async def later_applications(db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory) -> LaterApplications:
    applied_1 = seeded_history.on_branch(MAIN)[0]
    first_at = applied_1.at.add(minutes=1)
    second_at = applied_1.at.add(minutes=2)
    second_id = await seed_application(
        db=db,
        schema_change_id=applied_1.id,
        branch=BRANCH_WITH_RUNNING_CHANGE,
        status=SchemaChangeApplicationStatus.RUNNING,
        at=second_at,
    )
    first_id = await seed_application(
        db=db,
        schema_change_id=applied_1.id,
        branch=BRANCH_WITH_CHANGES,
        status=SchemaChangeApplicationStatus.APPLIED,
        at=first_at,
    )
    return LaterApplications(first_id=first_id, first_at=first_at, second_id=second_id, second_at=second_at)


@pytest.fixture(scope="class")
async def applications_linked_to_the_first_operation(
    db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
) -> None:
    """Add three applications to the last schema change of main, each with migration records that its first operation caused.

    Two of them share their `at`. Their IDs sort in neither the order of their `at` nor the order they are created in.
    """
    last_main_change = seeded_history.on_branch(MAIN)[-1]
    lowest_id, middle_id, highest_id = sorted(str(UUIDT()) for _ in range(3))
    repository = build_schema_change_repository(db=db)
    applications = [
        (
            lowest_id,
            last_main_change.at.add(minutes=2),
            [attribute_migration(field_name="last", causes=[stated_cause(position=0)])],
        ),
        (
            highest_id,
            last_main_change.at.add(minutes=1),
            [attribute_migration(field_name="tied_highest_id", causes=[derived_cause(position=0)])],
        ),
        (
            middle_id,
            last_main_change.at.add(minutes=1),
            [
                attribute_migration(field_name="tied_middle_id_first", causes=[stated_cause(position=0)]),
                attribute_migration(field_name="tied_middle_id_second", causes=[derived_cause(position=0)]),
            ],
        ),
    ]
    for application_id, at, migrations in applications:
        await seed_application(
            db=db,
            schema_change_id=last_main_change.id,
            branch=BRANCH_WITH_CHANGES,
            status=SchemaChangeApplicationStatus.APPLIED,
            at=at,
            uuid=application_id,
        )
        await repository.create_migration_records(application_id=application_id, migrations=migrations)


@dataclass(frozen=True)
class OperationMigrationPageCase:
    name: str
    offset: int
    expected_links: list[tuple[str | None, str, int, str, str]]
    """Each link on the page, as the field name, the migration name, the position and the status of its migration
    record, and its cause."""


OPERATION_MIGRATION_PAGE_CASES: list[OperationMigrationPageCase] = [
    OperationMigrationPageCase(
        name="first_page",
        offset=0,
        expected_links=[
            ("color", "node.attribute.add", 0, "applied", "stated"),
            ("name", "attribute.kind.update", 1, "failed", "derived"),
            ("description", "node.attribute.add", 2, "waiting", "stated"),
            ("tied_middle_id_first", "node.attribute.add", 0, "waiting", "stated"),
        ],
    ),
    OperationMigrationPageCase(
        name="second_page",
        offset=OPERATION_MIGRATIONS_PAGE_SIZE,
        expected_links=[
            ("tied_middle_id_second", "node.attribute.add", 1, "waiting", "derived"),
            ("tied_highest_id", "node.attribute.add", 0, "waiting", "derived"),
            ("last", "node.attribute.add", 0, "waiting", "stated"),
        ],
    ),
    OperationMigrationPageCase(name="page_past_the_end", offset=8, expected_links=[]),
]


class TestSchemaChangeHistoryReader:
    async def test_list_returns_the_most_recently_created_first(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, failed, applied_2, running, applied_3 = seeded_history.on_branch(MAIN)

        page = await build_schema_change_history_reader(db=db).list_schema_changes(branch=MAIN, limit=10, offset=0)

        assert page.count == 5
        assert _ids(page) == [applied_3.id, running.id, applied_2.id, failed.id, applied_1.id]
        assert [
            (
                entry.schema_change.status,
                entry.schema_change.version,
                str(entry.parent.uuid) if entry.parent else None,
                entry.schema_change.applied_at,
            )
            for entry in page.entries
        ] == [
            (SchemaChangeStatus.APPLIED, 3, applied_2.id, applied_3.at.to_string()),
            (SchemaChangeStatus.RUNNING, None, None, None),
            (SchemaChangeStatus.APPLIED, 2, applied_1.id, applied_2.at.to_string()),
            (SchemaChangeStatus.FAILED, None, None, None),
            (SchemaChangeStatus.APPLIED, 1, None, applied_1.at.to_string()),
        ]

    async def test_list_pages_with_limit_and_offset_and_counts_all_pages(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, failed, applied_2, _, _ = seeded_history.on_branch(MAIN)
        reader = build_schema_change_history_reader(db=db)

        middle_page = await reader.list_schema_changes(branch=MAIN, limit=2, offset=2)
        last_page = await reader.list_schema_changes(branch=MAIN, limit=2, offset=4)

        assert (middle_page.count, _ids(middle_page)) == (5, [applied_2.id, failed.id])
        assert (last_page.count, _ids(last_page)) == (5, [applied_1.id])

    async def test_list_filters_by_status(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        _, failed, _, running, _ = seeded_history.on_branch(MAIN)

        page = await build_schema_change_history_reader(db=db).list_schema_changes(
            branch=MAIN, limit=10, offset=0, statuses=[SchemaChangeStatus.FAILED, SchemaChangeStatus.RUNNING]
        )

        assert (page.count, _ids(page)) == (2, [running.id, failed.id])

    async def test_list_returns_the_schema_changes_of_the_branch_only(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        failed, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
        last_main_change = seeded_history.applied_on_branch(MAIN)[-1]
        reader = build_schema_change_history_reader(db=db)

        page = await reader.list_schema_changes(branch=BRANCH_WITH_CHANGES, limit=10, offset=0)
        running_page = await reader.list_schema_changes(branch=BRANCH_WITH_RUNNING_CHANGE, limit=10, offset=0)

        assert (page.count, _ids(page)) == (3, [applied_5.id, applied_4.id, failed.id])
        assert [
            (entry.schema_change.branch, entry.schema_change.version, entry.parent.branch if entry.parent else None)
            for entry in page.entries
        ] == [
            (BRANCH_WITH_CHANGES, 5, BRANCH_WITH_CHANGES),
            (BRANCH_WITH_CHANGES, 4, MAIN),
            (BRANCH_WITH_CHANGES, None, None),
        ]
        assert page.entries[1].parent is not None
        assert str(page.entries[1].parent.uuid) == last_main_change.id
        assert page.entries[1].parent.version == 3
        assert (running_page.count, _ids(running_page)) == (
            1,
            [seeded_history.on_branch(BRANCH_WITH_RUNNING_CHANGE)[0].id],
        )

    async def test_operations_come_in_pages_with_the_count_of_each_schema_change(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        main_change = seeded_history.on_branch(MAIN)[0]
        running_branch_change = seeded_history.on_branch(BRANCH_WITH_RUNNING_CHANGE)[0]
        schema_change_ids = [main_change.id, running_branch_change.id]
        reader = build_schema_change_history_reader(db=db)

        second_pages = await reader.list_operations(
            schema_change_ids=schema_change_ids, limit=OPERATIONS_PAGE_SIZE, offset=OPERATIONS_PAGE_SIZE
        )
        last_pages = await reader.list_operations(
            schema_change_ids=schema_change_ids, limit=OPERATIONS_PAGE_SIZE, offset=2 * OPERATIONS_PAGE_SIZE
        )

        assert sorted(second_pages) == sorted(schema_change_ids)
        for schema_change_id in schema_change_ids:
            assert second_pages[schema_change_id].count == NBR_OPERATIONS
            assert [
                (stored.position, stored.operation.value) for stored in second_pages[schema_change_id].operations
            ] == [(3, seeded_operation_value(3)), (4, seeded_operation_value(4)), (5, seeded_operation_value(5))]
            assert last_pages[schema_change_id].count == NBR_OPERATIONS
            assert [
                (stored.position, stored.operation.value) for stored in last_pages[schema_change_id].operations
            ] == [(6, seeded_operation_value(6))]

    async def test_applications_come_in_pages_in_the_order_of_at_with_the_count_of_each_schema_change(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        later_applications: LaterApplications,
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        schema_change_ids = [applied_1.id, failed.id]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_applications(schema_change_ids=schema_change_ids, limit=2, offset=0)
        second_pages = await reader.list_applications(schema_change_ids=schema_change_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_applications(schema_change_ids=schema_change_ids, limit=2, offset=3)

        def describe(page: SchemaChangeApplicationPage) -> tuple[int, list[tuple[str, str, str, str, str | None]]]:
            return page.count, [
                (
                    application.uuid,
                    application.status.value,
                    application.branch,
                    application.at,
                    application.error,
                )
                for application in page.applications
            ]

        assert {key: describe(page) for key, page in first_pages.items()} == {
            applied_1.id: (
                3,
                [
                    (applied_1.application_id, "applied", MAIN, applied_1.at.to_string(), None),
                    (
                        later_applications.first_id,
                        "applied",
                        BRANCH_WITH_CHANGES,
                        later_applications.first_at.to_string(),
                        None,
                    ),
                ],
            ),
            failed.id: (1, [(failed.application_id, "failed", MAIN, failed.at.to_string(), SEEDED_FAILURE_ERROR)]),
        }
        assert {key: describe(page) for key, page in second_pages.items()} == {
            applied_1.id: (
                3,
                [
                    (
                        later_applications.second_id,
                        "running",
                        BRANCH_WITH_RUNNING_CHANGE,
                        later_applications.second_at.to_string(),
                        None,
                    )
                ],
            ),
            failed.id: (1, []),
        }
        assert {key: describe(page) for key, page in pages_past_the_end.items()} == {
            applied_1.id: (3, []),
            failed.id: (1, []),
        }

    async def test_migration_records_come_in_pages_in_the_order_of_position_with_the_count_of_each_application(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        later_applications: LaterApplications,
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        application_ids = [applied_1.application_id, failed.application_id, later_applications.first_id]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_migrations(application_ids=application_ids, limit=2, offset=0)
        second_pages = await reader.list_migrations(application_ids=application_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_migrations(application_ids=application_ids, limit=2, offset=3)

        def describe(
            page: SchemaChangeMigrationPage,
        ) -> tuple[int, list[tuple[int, str, str | None, str, int | None, list[str]]]]:
            return page.count, [
                (
                    migration.position,
                    migration.migration_name,
                    migration.field_name,
                    migration.status.value,
                    migration.nbr_migrations_executed,
                    list(migration.errors),
                )
                for migration in page.migrations
            ]

        assert {key: describe(page) for key, page in first_pages.items()} == {
            applied_1.application_id: (
                3,
                [
                    (0, "node.attribute.add", "color", "applied", 0, []),
                    (1, "attribute.kind.update", "name", "failed", None, [MIGRATION_ERROR]),
                ],
            ),
            failed.application_id: (
                3,
                [
                    (0, "node.attribute.add", "color", "rolled_back", 0, []),
                    (1, "attribute.kind.update", "name", "failed", None, [MIGRATION_ERROR]),
                ],
            ),
            later_applications.first_id: (0, []),
        }
        assert {key: describe(page) for key, page in second_pages.items()} == {
            applied_1.application_id: (3, [(2, "node.attribute.add", "description", "waiting", None, [])]),
            failed.application_id: (3, [(2, "node.attribute.add", "description", "cancelled", None, [])]),
            later_applications.first_id: (0, []),
        }
        assert {key: describe(page) for key, page in pages_past_the_end.items()} == {
            applied_1.application_id: (3, []),
            failed.application_id: (3, []),
            later_applications.first_id: (0, []),
        }

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in OPERATION_MIGRATION_PAGE_CASES])
    async def test_migration_records_of_an_operation_come_in_pages_in_the_order_of_their_application_with_the_count(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        applications_linked_to_the_first_operation: None,
        test_case: OperationMigrationPageCase,
    ) -> None:
        key = SchemaOperationKey(schema_change_id=seeded_history.on_branch(MAIN)[-1].id, position=0)

        pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
            operations=[key], limit=OPERATION_MIGRATIONS_PAGE_SIZE, offset=test_case.offset
        )

        assert {page_key: _describe_links(page) for page_key, page in pages.items()} == {
            key: (7, test_case.expected_links)
        }

    async def test_migration_records_of_the_operations_of_several_schema_changes_come_from_one_call(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        first_operation = SchemaOperationKey(schema_change_id=applied_1.id, position=0)
        operation_without_link = SchemaOperationKey(schema_change_id=applied_1.id, position=1)
        third_operation = SchemaOperationKey(schema_change_id=applied_1.id, position=2)
        third_operation_of_failed = SchemaOperationKey(schema_change_id=failed.id, position=2)
        operation_not_stored = SchemaOperationKey(schema_change_id=applied_1.id, position=NBR_OPERATIONS)
        operation_of_an_unknown_schema_change = SchemaOperationKey(
            schema_change_id=UNKNOWN_SCHEMA_CHANGE_ID, position=0
        )

        pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
            operations=[
                first_operation,
                operation_without_link,
                third_operation,
                third_operation_of_failed,
                operation_not_stored,
                operation_of_an_unknown_schema_change,
            ],
            limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT,
            offset=0,
        )

        assert {key: _describe_links(page) for key, page in pages.items()} == {
            first_operation: (
                3,
                [
                    ("color", "node.attribute.add", 0, "applied", "stated"),
                    ("name", "attribute.kind.update", 1, "failed", "derived"),
                    ("description", "node.attribute.add", 2, "waiting", "stated"),
                ],
            ),
            operation_without_link: (0, []),
            third_operation: (1, [("name", "attribute.kind.update", 1, "failed", "stated")]),
            third_operation_of_failed: (1, [("name", "attribute.kind.update", 1, "failed", "stated")]),
        }
        assert pages[first_operation].links[1].migration.uuid == pages[third_operation].links[0].migration.uuid

    async def test_a_migration_record_that_hangs_from_no_application_is_neither_listed_nor_counted(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        """Change the seeded data, so this test comes after every other test of the class."""
        failed = seeded_history.on_branch(MAIN)[1]
        key = SchemaOperationKey(schema_change_id=failed.id, position=0)
        await db.execute_query(
            query=f"""
            MATCH (:{SchemaChangeRecordLabel.APPLICATION.value} {{uuid: $application_id}})
                -[edge:{SchemaChangeEdgeType.SCHEMA_APPLICATION_HAS_MIGRATION.value}]->
                (:{SchemaChangeRecordLabel.MIGRATION.value} {{position: 0}})
            DELETE edge
            """,
            params={"application_id": failed.application_id},
            name="test_detach_migration_record_from_application",
        )

        pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
            operations=[key], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
        )

        assert {page_key: _describe_links(page) for page_key, page in pages.items()} == {
            key: (
                2,
                [
                    ("name", "attribute.kind.update", 1, "failed", "derived"),
                    ("description", "node.attribute.add", 2, "cancelled", "stated"),
                ],
            )
        }
