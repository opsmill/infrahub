from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.uuidt import UUIDT

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT
from infrahub.core.schema_change.enums import (
    SchemaChangeLeftOutReason,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_history_reader, build_schema_change_repository
from infrahub.core.schema_change.history_reader import SchemaChangeCountQuery, SchemaChangeListQuery, SchemaOperationKey
from infrahub.core.schema_change.models import StoredLeftOutOperation
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import (
    BUILT_IMPACT_NBR_OPERATIONS,
    BUILT_IMPACT_SUMMARY,
    SEEDED_FAILING_NODE_DETAIL,
    SEEDED_FAILING_NODE_ID,
    STAGING_USER_ID,
    MigrationRecordSeed,
    StepSeed,
    ValidationRecordSeed,
    read_load_step_id,
    seed_application_with_steps,
    seed_impact_with_steps,
    stage_with_completed_impact,
    store_applied_schema_change,
    store_failed_apply,
)
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema_change import (
    SEEDED_FAILURE_ERROR,
    SEEDED_SUMMARY,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChangeHistory,
    attribute_migration,
    build_seeded_operations,
    derived_cause,
    seed_schema_change_history,
    seeded_operation_value,
    stated_cause,
)

if TYPE_CHECKING:
    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.history_reader import (
        SchemaChangeHistoryPage,
        SchemaChangeMigrationPage,
        SchemaChangeStepPage,
        SchemaChangeStepWithApplicationPage,
        SchemaChangeValidationPage,
        SchemaOperationMigrationPage,
    )
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.database import InfrahubDatabase
    from tests.component.core.schema_change.helpers import SeededStepParent

MAIN = "main"
BRANCH_WITH_CHANGES = "branch-with-changes"
BRANCH_WITH_RUNNING_CHANGE = "branch-with-running-change"
NBR_OPERATIONS = 7
OPERATIONS_PAGE_SIZE = 3
OPERATION_MIGRATIONS_PAGE_SIZE = 4
MIGRATION_ERROR = "The migration found an attribute it cannot convert"
UNKNOWN_SCHEMA_CHANGE_ID = "3f9c2b1e-6d4a-4c8f-9e7b-0a5d1c2e3f40"
UNKNOWN_STEP_ID = "7a1d4c9e-2b6f-4e83-a5c0-9d3f1b8e6a24"
UNKNOWN_IMPACT_ID = "9b2e6d1c-3f5a-4d78-b0c4-6e1a2f3d4c5b"
BRANCH_WITH_RUNNING_IMPACT = "branch-with-running-impact"
UNKNOWN_VALIDATION_ID = "c5e8a2f1-4b7d-4a39-8e60-1f2d3c4b5a69"
VALIDATION_ERROR = "The validation could not read the nodes"
FIRST_FAILING_NODE = ("18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d", "The value red is duplicated")
SECOND_FAILING_NODE = ("18a2cd60-3333-4a6b-9c3d-2e4f6a8b0c1d", "")
LEFT_OUT_OPERATIONS = (
    '[{"position": 0, "operation": {"operation_type": "element_property", "kind": "TestCar", '
    '"section": "attributes", "element_name": "color", "property_name": "label", "value": "Color 0"}, '
    '"reason": "already_exists_on_default_branch"}]'
)
LEFT_OUT_OPERATION_RECORDS = (
    StoredLeftOutOperation(
        position=0,
        operation=SchemaOperation(
            operation_type=SchemaOperationType.ELEMENT_PROPERTY,
            kind="TestCar",
            section=SchemaOperationSection.ATTRIBUTES,
            element_name="color",
            property_name="label",
            value="Color 0",
        ),
        reason=SchemaChangeLeftOutReason.ALREADY_EXISTS_ON_DEFAULT_BRANCH,
    ),
)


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


def _describe_causes(causes: tuple[SchemaItemCause, ...]) -> list[tuple[int, str]]:
    return [(cause.operation_position, cause.cause.value) for cause in causes]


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
    first_step_ids: list[str]
    """The first application has two steps for the schema change, and no migration record."""

    second_id: str
    second_at: Timestamp
    second_step_id: str


@pytest.fixture(scope="class")
async def later_applications(db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory) -> LaterApplications:
    applied_1 = seeded_history.on_branch(MAIN)[0]
    first_at = applied_1.at.add(minutes=1)
    second_at = applied_1.at.add(minutes=2)
    second = await seed_application_with_steps(
        db=db,
        branch=MAIN,
        application_type="merge",
        source_branch=BRANCH_WITH_RUNNING_CHANGE,
        status="running",
        at=second_at,
        steps=[StepSeed(direction="default_on_branch", status="running", schema_change_id=applied_1.id, at=second_at)],
    )
    first = await seed_application_with_steps(
        db=db,
        branch=MAIN,
        application_type="merge",
        source_branch=BRANCH_WITH_CHANGES,
        status="applied",
        at=first_at,
        steps=[
            StepSeed(direction="default_on_branch", status="applied", schema_change_id=applied_1.id, at=first_at),
            StepSeed(direction="default_on_branch", status="applied", schema_change_id=applied_1.id, at=first_at),
        ],
    )
    return LaterApplications(
        first_id=first.id,
        first_at=first_at,
        first_step_ids=[step.id for step in first.steps],
        second_id=second.id,
        second_at=second_at,
        second_step_id=second.steps[0].id,
    )


@pytest.fixture(scope="class")
async def applications_linked_to_the_first_operation(
    db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
) -> None:
    """Add three applications to the last schema change of main, each with migration records that its first operation caused.

    Two of them share their `at`. Their IDs sort in neither the order of their `at` nor the order they are created in.
    One of them has two steps, created in the reverse order of their position.
    """
    last_main_change = seeded_history.on_branch(MAIN)[-1]
    lowest_id, middle_id, highest_id = sorted(str(UUIDT()) for _ in range(3))

    def step(at: Timestamp, migrations: list[MigrationRecordSeed], position: int | None = None) -> StepSeed:
        return StepSeed(
            direction="default_on_branch",
            status="applied",
            schema_change_id=last_main_change.id,
            position=position,
            at=at,
            migrations=migrations,
        )

    last_at = last_main_change.at.add(minutes=2)
    tied_at = last_main_change.at.add(minutes=1)
    applications = [
        (
            lowest_id,
            last_at,
            [step(at=last_at, migrations=[MigrationRecordSeed(field_name="last", causes=((0, "stated"),))])],
        ),
        (
            highest_id,
            tied_at,
            [
                step(
                    at=tied_at, migrations=[MigrationRecordSeed(field_name="tied_highest_id", causes=((0, "derived"),))]
                )
            ],
        ),
        (
            middle_id,
            tied_at,
            [
                step(
                    at=tied_at,
                    position=1,
                    migrations=[MigrationRecordSeed(field_name="tied_middle_id_later_step", causes=((0, "stated"),))],
                ),
                step(
                    at=tied_at,
                    position=0,
                    migrations=[
                        MigrationRecordSeed(field_name="tied_middle_id_first", causes=((0, "stated"),)),
                        MigrationRecordSeed(field_name="tied_middle_id_second", causes=((0, "derived"),)),
                    ],
                ),
            ],
        ),
    ]
    for application_id, at, steps in applications:
        await seed_application_with_steps(
            db=db,
            branch=MAIN,
            application_type="merge",
            source_branch=BRANCH_WITH_CHANGES,
            status="applied",
            at=at,
            steps=steps,
            uuid=application_id,
        )


@dataclass(frozen=True)
class BranchMergeAndImpact:
    merge: SeededStepParent
    """Its steps are created out of the order of their position."""

    merge_at: Timestamp
    impact: SeededStepParent
    """Its three steps are created out of the order of their position."""


@pytest.fixture(scope="class")
async def branch_merge_and_impact(
    db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
) -> BranchMergeAndImpact:
    """Add a merge of the branch with changes that was rolled back, and an impact of that branch."""
    main_change = seeded_history.applied_on_branch(MAIN)[1]
    _, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
    merge_at = applied_5.at.add(minutes=5)
    merge = await seed_application_with_steps(
        db=db,
        branch=MAIN,
        application_type="merge",
        status="rolled_back",
        at=merge_at,
        source_branch=BRANCH_WITH_CHANGES,
        error=SEEDED_FAILURE_ERROR,
        steps=[
            StepSeed(
                direction="branch_on_default",
                status="skipped",
                schema_change_id=applied_5.id,
                position=2,
                left_out_operations=LEFT_OUT_OPERATIONS,
            ),
            StepSeed(
                direction="default_on_branch",
                status="rolled_back",
                schema_change_id=main_change.id,
                position=0,
                at=merge_at.add(minutes=1),
            ),
            StepSeed(
                direction="branch_on_default",
                status="failed",
                schema_change_id=applied_4.id,
                position=1,
                at=merge_at.add(minutes=2),
                error=SEEDED_FAILURE_ERROR,
                migrations=[
                    MigrationRecordSeed(
                        field_name="merged", status="failed", errors=(MIGRATION_ERROR,), causes=((0, "stated"),)
                    )
                ],
            ),
        ],
    )
    impact = await seed_impact_with_steps(
        db=db,
        branch=BRANCH_WITH_CHANGES,
        calculated_at=merge_at.add(minutes=10),
        branched_from=main_change.at,
        steps=[
            StepSeed(
                direction="branch_on_default",
                status="skipped",
                schema_change_id=applied_5.id,
                position=1,
                left_out_operations=LEFT_OUT_OPERATIONS,
            ),
            StepSeed(
                direction="branch_on_default",
                status="passes",
                schema_change_id=applied_4.id,
                position=0,
                migrations=[MigrationRecordSeed(field_name="planned", status="planned", causes=((0, "stated"),))],
            ),
            StepSeed(direction="default_on_branch", status="not_checked", schema_change_id=main_change.id, position=2),
        ],
    )
    return BranchMergeAndImpact(merge=merge, merge_at=merge_at, impact=impact)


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
            ("tied_middle_id_later_step", "node.attribute.add", 0, "waiting", "stated"),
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

    async def test_list_filters_by_id_and_counts_the_schema_changes_it_returns(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, _, _, running, _ = seeded_history.on_branch(MAIN)
        reader = build_schema_change_history_reader(db=db)

        page = await reader.list_schema_changes(branch=MAIN, limit=10, offset=0, ids=[applied_1.id, running.id])
        count = await reader.count_schema_changes(branch=MAIN, ids=[applied_1.id, running.id])

        assert (page.count, _ids(page)) == (2, [running.id, applied_1.id])
        assert count == 2

    async def test_list_by_id_keeps_the_schema_changes_with_a_status_given_and_pages_them(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, failed, _, running, _ = seeded_history.on_branch(MAIN)
        reader = build_schema_change_history_reader(db=db)
        ids = [applied_1.id, failed.id, running.id]
        statuses = [SchemaChangeStatus.FAILED, SchemaChangeStatus.RUNNING]

        first_page = await reader.list_schema_changes(branch=MAIN, limit=1, offset=0, ids=ids, statuses=statuses)
        second_page = await reader.list_schema_changes(branch=MAIN, limit=1, offset=1, ids=ids, statuses=statuses)

        assert (first_page.count, _ids(first_page)) == (2, [running.id])
        assert (second_page.count, _ids(second_page)) == (2, [failed.id])

    async def test_list_by_id_leaves_out_the_schema_changes_of_another_branch(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1 = seeded_history.on_branch(MAIN)[0]
        other_branch_change = seeded_history.on_branch(BRANCH_WITH_CHANGES)[0]
        reader = build_schema_change_history_reader(db=db)

        page = await reader.list_schema_changes(
            branch=MAIN, limit=10, offset=0, ids=[applied_1.id, other_branch_change.id, UNKNOWN_SCHEMA_CHANGE_ID]
        )
        other_branch_only = await reader.list_schema_changes(
            branch=MAIN, limit=10, offset=0, ids=[other_branch_change.id]
        )

        assert (page.count, _ids(page)) == (1, [applied_1.id])
        assert (other_branch_only.count, _ids(other_branch_only)) == (0, [])

    async def test_list_with_an_empty_list_of_ids_returns_no_schema_change(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        reader = build_schema_change_history_reader(db=db)

        page = await reader.list_schema_changes(branch=MAIN, limit=10, offset=0, ids=[])
        count = await reader.count_schema_changes(branch=MAIN, ids=[])

        assert (page.count, _ids(page), count) == (0, [], 0)

    async def test_list_and_count_by_id_start_from_the_index_of_the_schema_change_id(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1 = seeded_history.on_branch(MAIN)[0]
        await refresh_planner_statistics(db=db)
        list_query = await SchemaChangeListQuery.init(
            db=db, branch_name=MAIN, statuses=None, ids=[applied_1.id], limit=10, offset=0
        )
        count_query = await SchemaChangeCountQuery.init(db=db, branch_name=MAIN, statuses=None, ids=[applied_1.id])

        for query in (list_query, count_query):
            plan_operators = await explain_plan_operators(db=db, query=query)
            operator_types = [operator.partition(": ")[0] for operator in plan_operators]

            uuid_seeks = [
                operator
                for operator in plan_operators
                if "IndexSeek" in operator.partition(": ")[0] and "SchemaChange(uuid)" in operator
            ]
            assert len(uuid_seeks) == 1, plan_operators
            assert [operator for operator in plan_operators if "SchemaChange(branch)" in operator] == []
            assert [
                operator_type
                for operator_type in operator_types
                if operator_type.startswith(("AllNodesScan", "NodeByLabelScan"))
            ] == [], plan_operators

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

    async def test_steps_of_a_schema_change_come_in_pages_by_application_then_position_with_their_application(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        later_applications: LaterApplications,
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        schema_change_ids = [applied_1.id, failed.id]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_schema_change_steps(schema_change_ids=schema_change_ids, limit=2, offset=0)
        second_pages = await reader.list_schema_change_steps(schema_change_ids=schema_change_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_schema_change_steps(
            schema_change_ids=schema_change_ids, limit=2, offset=4
        )

        def describe(
            page: SchemaChangeStepWithApplicationPage,
        ) -> tuple[int, list[tuple[str, int, str, str, str, str, str | None]]]:
            return page.count, [
                (
                    entry.step.uuid,
                    entry.step.position,
                    entry.application.uuid,
                    entry.application.status.value,
                    entry.application.target_branch,
                    entry.application.at,
                    entry.application.error,
                )
                for entry in page.steps
            ]

        first_at = later_applications.first_at.to_string()
        first_step_id, second_step_id = later_applications.first_step_ids
        assert {key: describe(page) for key, page in first_pages.items()} == {
            applied_1.id: (
                4,
                [
                    (
                        await read_load_step_id(db=db, application_id=applied_1.application_id),
                        0,
                        applied_1.application_id,
                        "applied",
                        MAIN,
                        applied_1.at.to_string(),
                        None,
                    ),
                    (first_step_id, 0, later_applications.first_id, "applied", MAIN, first_at, None),
                ],
            ),
            failed.id: (
                1,
                [
                    (
                        await read_load_step_id(db=db, application_id=failed.application_id),
                        0,
                        failed.application_id,
                        "failed",
                        MAIN,
                        failed.at.to_string(),
                        SEEDED_FAILURE_ERROR,
                    )
                ],
            ),
        }
        assert {key: describe(page) for key, page in second_pages.items()} == {
            applied_1.id: (
                4,
                [
                    (second_step_id, 1, later_applications.first_id, "applied", MAIN, first_at, None),
                    (
                        later_applications.second_step_id,
                        0,
                        later_applications.second_id,
                        "running",
                        MAIN,
                        later_applications.second_at.to_string(),
                        None,
                    ),
                ],
            ),
            failed.id: (1, []),
        }
        assert {key: describe(page) for key, page in pages_past_the_end.items()} == {
            applied_1.id: (4, []),
            failed.id: (1, []),
        }

    async def test_steps_of_a_schema_change_are_those_of_its_applications_and_not_those_of_an_impact(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        branch_merge_and_impact: BranchMergeAndImpact,
    ) -> None:
        _, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
        merge = branch_merge_and_impact.merge
        merge_step_ids = {step.position: step.id for step in merge.steps}
        merge_application = (
            merge.id,
            "merge",
            "rolled_back",
            MAIN,
            BRANCH_WITH_CHANGES,
            branch_merge_and_impact.merge_at.to_string(),
        )

        pages = await build_schema_change_history_reader(db=db).list_schema_change_steps(
            schema_change_ids=[applied_4.id, applied_5.id], limit=10, offset=0
        )

        assert {
            key: (
                page.count,
                [
                    (
                        entry.step.uuid,
                        entry.step.status.value,
                        (
                            entry.application.uuid,
                            entry.application.application_type.value,
                            entry.application.status.value,
                            entry.application.target_branch,
                            entry.application.source_branch,
                            entry.application.at,
                        ),
                    )
                    for entry in page.steps
                ],
            )
            for key, page in pages.items()
        } == {
            applied_4.id: (
                2,
                [
                    (
                        await read_load_step_id(db=db, application_id=applied_4.application_id),
                        "applied",
                        (
                            applied_4.application_id,
                            "load",
                            "applied",
                            BRANCH_WITH_CHANGES,
                            None,
                            applied_4.at.to_string(),
                        ),
                    ),
                    (merge_step_ids[1], "failed", merge_application),
                ],
            ),
            applied_5.id: (
                2,
                [
                    (
                        await read_load_step_id(db=db, application_id=applied_5.application_id),
                        "applied",
                        (
                            applied_5.application_id,
                            "load",
                            "applied",
                            BRANCH_WITH_CHANGES,
                            None,
                            applied_5.at.to_string(),
                        ),
                    ),
                    (merge_step_ids[2], "skipped", merge_application),
                ],
            ),
        }

    async def test_steps_come_in_pages_in_the_order_of_position_with_the_count_of_each_application(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        branch_merge_and_impact: BranchMergeAndImpact,
    ) -> None:
        main_change = seeded_history.applied_on_branch(MAIN)[1]
        _, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
        merge = branch_merge_and_impact.merge
        merge_at = branch_merge_and_impact.merge_at
        merge_step_ids = {step.position: step.id for step in merge.steps}
        parent_ids = [merge.id, applied_4.application_id]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_steps(parent_ids=parent_ids, limit=2, offset=0)
        second_pages = await reader.list_steps(parent_ids=parent_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_steps(parent_ids=parent_ids, limit=2, offset=3)

        def describe(
            page: SchemaChangeStepPage,
        ) -> tuple[
            int, list[tuple[str, int, str, str, str | None, str, str, tuple[StoredLeftOutOperation, ...], str | None]]
        ]:
            return page.count, [
                (
                    step.uuid,
                    step.position,
                    step.direction.value,
                    step.status.value,
                    step.at,
                    step.summary,
                    step.source_schema_change_id,
                    step.left_out_operations,
                    step.error,
                )
                for step in page.steps
            ]

        load_step_id = await read_load_step_id(db=db, application_id=applied_4.application_id)
        assert {key: describe(page) for key, page in first_pages.items()} == {
            merge.id: (
                3,
                [
                    (
                        merge_step_ids[0],
                        0,
                        "default_on_branch",
                        "rolled_back",
                        merge_at.add(minutes=1).to_string(),
                        SEEDED_SUMMARY,
                        main_change.id,
                        (),
                        None,
                    ),
                    (
                        merge_step_ids[1],
                        1,
                        "branch_on_default",
                        "failed",
                        merge_at.add(minutes=2).to_string(),
                        SEEDED_SUMMARY,
                        applied_4.id,
                        (),
                        SEEDED_FAILURE_ERROR,
                    ),
                ],
            ),
            applied_4.application_id: (
                1,
                [
                    (
                        load_step_id,
                        0,
                        "direct",
                        "applied",
                        applied_4.at.to_string(),
                        SEEDED_SUMMARY,
                        applied_4.id,
                        (),
                        None,
                    )
                ],
            ),
        }
        assert {key: describe(page) for key, page in second_pages.items()} == {
            merge.id: (
                3,
                [
                    (
                        merge_step_ids[2],
                        2,
                        "branch_on_default",
                        "skipped",
                        None,
                        SEEDED_SUMMARY,
                        applied_5.id,
                        LEFT_OUT_OPERATION_RECORDS,
                        None,
                    )
                ],
            ),
            applied_4.application_id: (1, []),
        }
        assert {key: describe(page) for key, page in pages_past_the_end.items()} == {
            merge.id: (3, []),
            applied_4.application_id: (1, []),
        }

    async def test_migration_records_come_in_pages_in_the_order_of_position_with_the_count_of_each_step(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        later_applications: LaterApplications,
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        applied_step_id = await read_load_step_id(db=db, application_id=applied_1.application_id)
        failed_step_id = await read_load_step_id(db=db, application_id=failed.application_id)
        step_ids = [applied_step_id, failed_step_id, *later_applications.first_step_ids]
        steps_without_migration: dict[str, tuple[int, list[object]]] = {
            step_id: (0, []) for step_id in later_applications.first_step_ids
        }
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_migrations(step_ids=step_ids, limit=2, offset=0)
        second_pages = await reader.list_migrations(step_ids=step_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_migrations(step_ids=step_ids, limit=2, offset=3)

        def describe(
            page: SchemaChangeMigrationPage,
        ) -> tuple[int, list[tuple[int, str, str | None, str, int | None, list[str]]]]:
            return page.count, [
                (
                    caused.migration.position,
                    caused.migration.migration_name,
                    caused.migration.field_name,
                    caused.migration.status.value,
                    caused.migration.nbr_migrations_executed,
                    list(caused.migration.errors),
                )
                for caused in page.migrations
            ]

        assert len(steps_without_migration) == 2
        assert {key: describe(page) for key, page in first_pages.items()} == {
            applied_step_id: (
                3,
                [
                    (0, "node.attribute.add", "color", "applied", 0, []),
                    (1, "attribute.kind.update", "name", "failed", None, [MIGRATION_ERROR]),
                ],
            ),
            failed_step_id: (
                3,
                [
                    (0, "node.attribute.add", "color", "rolled_back", 0, []),
                    (1, "attribute.kind.update", "name", "failed", None, [MIGRATION_ERROR]),
                ],
            ),
            **steps_without_migration,
        }
        assert {key: describe(page) for key, page in second_pages.items()} == {
            applied_step_id: (3, [(2, "node.attribute.add", "description", "waiting", None, [])]),
            failed_step_id: (3, [(2, "node.attribute.add", "description", "cancelled", None, [])]),
            **steps_without_migration,
        }
        assert {key: describe(page) for key, page in pages_past_the_end.items()} == {
            applied_step_id: (3, []),
            failed_step_id: (3, []),
            **steps_without_migration,
        }

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in OPERATION_MIGRATION_PAGE_CASES])
    async def test_migration_records_of_an_operation_come_in_pages_by_application_then_step_then_position_with_the_count(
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
            key: (8, test_case.expected_links)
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

    async def test_migration_records_of_a_load_come_with_their_causes_in_the_order_of_the_operations(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        applied_1, failed, *_ = seeded_history.on_branch(MAIN)
        reader = build_schema_change_history_reader(db=db)
        step_ids = [
            await read_load_step_id(db=db, application_id=applied_1.application_id),
            await read_load_step_id(db=db, application_id=failed.application_id),
        ]

        pages = await reader.list_migrations(step_ids=step_ids, limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0)

        expected = [[(0, "stated")], [(0, "derived"), (2, "stated")], [(0, "stated")]]
        assert [
            [_describe_causes(causes=caused.causes) for caused in pages[step_id].migrations] for step_id in step_ids
        ] == [expected, expected]

    async def test_migration_records_of_an_operation_leave_out_the_records_of_an_impact_that_is_not_the_impact_of_its_schema_change(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        branch_merge_and_impact: BranchMergeAndImpact,
    ) -> None:
        applied_4 = seeded_history.on_branch(BRANCH_WITH_CHANGES)[1]
        key = SchemaOperationKey(schema_change_id=applied_4.id, position=0)
        merge_steps = {step.position: step for step in branch_merge_and_impact.merge.steps}

        pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
            operations=[key], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
        )

        assert {page_key: _describe_links(page) for page_key, page in pages.items()} == {
            key: (1, [("merged", "node.attribute.add", 0, "failed", "stated")])
        }
        assert [link.migration.uuid for link in pages[key].links] == merge_steps[1].migration_ids

    async def test_steps_of_an_impact_come_in_pages_in_the_order_of_position_with_their_count(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        branch_merge_and_impact: BranchMergeAndImpact,
    ) -> None:
        main_change = seeded_history.applied_on_branch(MAIN)[1]
        _, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
        impact = branch_merge_and_impact.impact
        impact_step_ids = {step.position: step.id for step in impact.steps}
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_impact_steps(impact_ids=[impact.id], limit=2, offset=0)
        second_pages = await reader.list_impact_steps(impact_ids=[impact.id], limit=2, offset=2)

        assert {key: _describe_impact_steps(page) for key, page in first_pages.items()} == {
            impact.id: (
                3,
                [
                    (0, "branch_on_default", "passes", None, SEEDED_SUMMARY, applied_4.id),
                    (1, "branch_on_default", "skipped", None, SEEDED_SUMMARY, applied_5.id),
                ],
            )
        }
        assert {key: _describe_impact_steps(page) for key, page in second_pages.items()} == {
            impact.id: (3, [(2, "default_on_branch", "not_checked", None, SEEDED_SUMMARY, main_change.id)])
        }
        assert [step.uuid for step in first_pages[impact.id].steps] == [impact_step_ids[0], impact_step_ids[1]]
        assert [step.uuid for step in second_pages[impact.id].steps] == [impact_step_ids[2]]

    async def test_schema_change_of_each_step_comes_from_one_call_and_a_step_linked_to_none_has_no_key(
        self,
        db: InfrahubDatabase,
        seeded_history: SeededSchemaChangeHistory,
        branch_merge_and_impact: BranchMergeAndImpact,
    ) -> None:
        """Add an application to the seeded data, so this test comes after the tests that read the applications."""
        main_change = seeded_history.applied_on_branch(MAIN)[1]
        _, applied_4, applied_5 = seeded_history.on_branch(BRANCH_WITH_CHANGES)
        merge_step_ids = {step.position: step.id for step in branch_merge_and_impact.merge.steps}
        impact_step_ids = {step.position: step.id for step in branch_merge_and_impact.impact.steps}
        application_of_deleted_branch = await seed_application_with_steps(
            db=db,
            branch=MAIN,
            application_type="merge",
            status="applied",
            at=applied_5.at.add(minutes=30),
            source_branch="deleted-branch",
            steps=[
                StepSeed(
                    direction="branch_on_default",
                    status="skipped",
                    schema_change_id=None,
                    source_schema_change_id=UNKNOWN_SCHEMA_CHANGE_ID,
                )
            ],
        )
        [step_without_schema_change] = application_of_deleted_branch.steps

        schema_changes = await build_schema_change_history_reader(db=db).list_step_schema_changes(
            step_ids=[
                merge_step_ids[0],
                merge_step_ids[1],
                merge_step_ids[2],
                impact_step_ids[0],
                impact_step_ids[1],
                impact_step_ids[2],
                step_without_schema_change.id,
                UNKNOWN_STEP_ID,
            ]
        )

        assert {
            step_id: (schema_change.uuid, schema_change.branch, schema_change.version, schema_change.status.value)
            for step_id, schema_change in schema_changes.items()
        } == {
            merge_step_ids[0]: (main_change.id, MAIN, 2, "applied"),
            merge_step_ids[1]: (applied_4.id, BRANCH_WITH_CHANGES, 4, "applied"),
            merge_step_ids[2]: (applied_5.id, BRANCH_WITH_CHANGES, 5, "applied"),
            impact_step_ids[0]: (applied_4.id, BRANCH_WITH_CHANGES, 4, "applied"),
            impact_step_ids[1]: (applied_5.id, BRANCH_WITH_CHANGES, 5, "applied"),
            impact_step_ids[2]: (main_change.id, MAIN, 2, "applied"),
        }

    async def test_a_migration_record_that_hangs_from_no_application_is_neither_listed_nor_counted(
        self, db: InfrahubDatabase, seeded_history: SeededSchemaChangeHistory
    ) -> None:
        """Change the seeded data, so this test comes after every other test of the class."""
        failed = seeded_history.on_branch(MAIN)[1]
        key = SchemaOperationKey(schema_change_id=failed.id, position=0)
        await db.execute_query(
            query="""
            MATCH (:SchemaChangeApplication {uuid: $application_id})-[:SCHEMA_APPLICATION_HAS_STEP]->(:SchemaChangeStep)
                -[edge:SCHEMA_STEP_HAS_MIGRATION]->(:SchemaChangeMigration {position: 0})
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


@dataclass(frozen=True)
class MergesWithValidations:
    merge: SeededStepParent
    """Its first step holds three validation records and its second step none; four records hang from it directly."""

    other_merge: SeededStepParent
    """It has one step with no validation record, and one record that hangs from it directly."""


@pytest.fixture(scope="class")
async def merges_with_validations(db: InfrahubDatabase, empty_database_scope_class: None) -> MergesWithValidations:
    history = await seed_schema_change_history(
        db=db, branches=[BranchHistorySeed(branch=MAIN, changes=[SchemaChangeStatus.APPLIED])]
    )
    (main_change,) = history.on_branch(MAIN)
    merge = await seed_application_with_steps(
        db=db,
        branch=MAIN,
        application_type="merge",
        status="rolled_back",
        at=main_change.at.add(minutes=1),
        source_branch=BRANCH_WITH_CHANGES,
        steps=[
            StepSeed(
                direction="default_on_branch",
                status="rolled_back",
                schema_change_id=main_change.id,
                validations=[
                    ValidationRecordSeed(
                        field_name="color",
                        result="failed",
                        failing_nodes=(FIRST_FAILING_NODE, SECOND_FAILING_NODE),
                        failing_nodes_total=5,
                    ),
                    ValidationRecordSeed(field_name="name", causes=((0, "derived"),)),
                    ValidationRecordSeed(field_name="height", result="error"),
                ],
            ),
            StepSeed(direction="default_on_branch", status="not_reached", schema_change_id=main_change.id),
        ],
        final_validations=[
            ValidationRecordSeed(field_name="final_0"),
            ValidationRecordSeed(field_name="final_1", result="failed"),
            ValidationRecordSeed(field_name="final_2", result="error"),
            ValidationRecordSeed(field_name="final_3"),
        ],
    )
    other_merge = await seed_application_with_steps(
        db=db,
        branch=MAIN,
        application_type="merge",
        status="applied",
        at=main_change.at.add(minutes=2),
        source_branch=BRANCH_WITH_RUNNING_CHANGE,
        steps=[StepSeed(direction="default_on_branch", status="applied", schema_change_id=main_change.id)],
        final_validations=[ValidationRecordSeed(field_name="other_final_0", result="failed")],
    )
    return MergesWithValidations(merge=merge, other_merge=other_merge)


def _describe_validations(
    page: SchemaChangeValidationPage,
) -> tuple[int, list[tuple[int, str | None, str, str | None, int]]]:
    return page.count, [
        (
            caused.validation.position,
            caused.validation.field_name,
            caused.validation.result.value,
            caused.validation.error,
            caused.validation.failing_nodes_total,
        )
        for caused in page.validations
    ]


class TestSchemaChangeValidationReader:
    async def test_validations_of_steps_come_in_pages_in_the_order_of_position_with_their_count_and_no_failing_node(
        self, db: InfrahubDatabase, merges_with_validations: MergesWithValidations
    ) -> None:
        first_step, second_step = merges_with_validations.merge.steps
        step_ids = [first_step.id, second_step.id, UNKNOWN_STEP_ID]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_validations(step_ids=step_ids, limit=2, offset=0)
        second_pages = await reader.list_validations(step_ids=step_ids, limit=2, offset=2)
        pages_past_the_end = await reader.list_validations(step_ids=step_ids, limit=2, offset=3)

        assert {key: _describe_validations(page) for key, page in first_pages.items()} == {
            first_step.id: (3, [(0, "color", "failed", None, 5), (1, "name", "passed", None, 0)]),
            second_step.id: (0, []),
        }
        assert {key: _describe_validations(page) for key, page in second_pages.items()} == {
            first_step.id: (3, [(2, "height", "error", VALIDATION_ERROR, 0)]),
            second_step.id: (0, []),
        }
        assert {key: _describe_validations(page) for key, page in pages_past_the_end.items()} == {
            first_step.id: (3, []),
            second_step.id: (0, []),
        }
        validations = [caused.validation for caused in first_pages[first_step.id].validations]
        assert [validation.uuid for validation in validations] == first_step.validation_ids[:2]
        assert [
            (validation.constraint_name, validation.path_type.value, validation.schema_kind, validation.property_name)
            for validation in validations
        ] == [("attribute.optional.update", "attribute", "TestCar", "optional")] * 2

    async def test_validations_of_an_application_are_the_ones_that_hang_from_it_directly(
        self, db: InfrahubDatabase, merges_with_validations: MergesWithValidations
    ) -> None:
        merge = merges_with_validations.merge
        other_merge = merges_with_validations.other_merge
        (first_step, _) = merge.steps
        parent_ids = [merge.id, other_merge.id, first_step.id, UNKNOWN_SCHEMA_CHANGE_ID]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_parent_validations(parent_ids=parent_ids, limit=3, offset=0)
        second_pages = await reader.list_parent_validations(parent_ids=parent_ids, limit=3, offset=3)

        assert {key: _describe_validations(page) for key, page in first_pages.items()} == {
            merge.id: (
                4,
                [
                    (0, "final_0", "passed", None, 0),
                    (1, "final_1", "failed", None, 1),
                    (2, "final_2", "error", VALIDATION_ERROR, 0),
                ],
            ),
            other_merge.id: (1, [(0, "other_final_0", "failed", None, 1)]),
        }
        assert {key: _describe_validations(page) for key, page in second_pages.items()} == {
            merge.id: (4, [(3, "final_3", "passed", None, 0)]),
            other_merge.id: (1, []),
        }
        assert [caused.validation.uuid for caused in first_pages[merge.id].validations] == merge.final_validation_ids[
            :3
        ]

    async def test_failing_nodes_of_each_validation_come_from_one_call_with_their_total_and_their_details(
        self, db: InfrahubDatabase, merges_with_validations: MergesWithValidations
    ) -> None:
        merge = merges_with_validations.merge
        failed_of_step, passed_of_step, error_of_step = merge.steps[0].validation_ids
        failed_of_merge = merge.final_validation_ids[1]
        reader = build_schema_change_history_reader(db=db)

        failing_nodes = await reader.get_failing_nodes(
            validation_ids=[failed_of_step, passed_of_step, error_of_step, failed_of_merge, UNKNOWN_VALIDATION_ID]
        )

        assert {
            validation_id: (stored.total, stored.node_ids, stored.details)
            for validation_id, stored in failing_nodes.items()
        } == {
            failed_of_step: (
                5,
                (FIRST_FAILING_NODE[0], SECOND_FAILING_NODE[0]),
                (FIRST_FAILING_NODE[1], SECOND_FAILING_NODE[1]),
            ),
            passed_of_step: (0, (), ()),
            error_of_step: (0, (), ()),
            failed_of_merge: (1, (SEEDED_FAILING_NODE_ID,), (SEEDED_FAILING_NODE_DETAIL,)),
        }

    async def test_validation_records_of_a_step_come_with_their_causes_and_a_record_without_cause_has_none(
        self, db: InfrahubDatabase, merges_with_validations: MergesWithValidations
    ) -> None:
        first_step = merges_with_validations.merge.steps[0]

        pages = await build_schema_change_history_reader(db=db).list_validations(
            step_ids=[first_step.id], limit=10, offset=0
        )

        assert [
            (caused.validation.uuid, _describe_causes(causes=caused.causes))
            for caused in pages[first_step.id].validations
        ] == list(zip(first_step.validation_ids, [[], [(0, "derived")], []], strict=True))


@dataclass(frozen=True)
class StagedChangesWithImpacts:
    staged: StagedSchemaChange
    """Its impact is completed with one step, which holds two validation records of different constraints."""

    other_staged: StagedSchemaChange
    """A staged schema change of another branch, whose impact is completed in the same way."""

    running: StagedSchemaChange
    """A staged schema change of a third branch, whose impact is still running and has no step."""


@pytest.fixture(scope="class")
async def staged_changes_with_impacts(
    db: InfrahubDatabase, empty_database_scope_class: None
) -> StagedChangesWithImpacts:
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_WITH_CHANGES, operations=operations)
    other_staged = await stage_with_completed_impact(db=db, branch=BRANCH_WITH_RUNNING_CHANGE, operations=operations)
    running = await build_schema_change_repository(db=db).stage_schema_change(
        branch=BRANCH_WITH_RUNNING_IMPACT, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
    )
    assert running is not None
    return StagedChangesWithImpacts(staged=staged, other_staged=other_staged, running=running)


def _describe_impact_steps(
    page: SchemaChangeStepPage,
) -> tuple[int, list[tuple[int, str, str, str | None, str, str]]]:
    return page.count, [
        (step.position, step.direction.value, step.status.value, step.at, step.summary, step.source_schema_change_id)
        for step in page.steps
    ]


def _describe_constraints(page: SchemaChangeValidationPage) -> tuple[int, list[tuple[int, str, str | None, str]]]:
    return page.count, [
        (
            caused.validation.position,
            caused.validation.constraint_name,
            caused.validation.field_name,
            caused.validation.result.value,
        )
        for caused in page.validations
    ]


class TestSchemaChangeImpactReader:
    async def test_steps_of_impacts_come_in_pages_with_the_count_of_each_impact(
        self, db: InfrahubDatabase, staged_changes_with_impacts: StagedChangesWithImpacts
    ) -> None:
        staged = staged_changes_with_impacts.staged
        other_staged = staged_changes_with_impacts.other_staged
        running = staged_changes_with_impacts.running
        impact_ids = [staged.impact_id, other_staged.impact_id, running.impact_id, UNKNOWN_IMPACT_ID]
        reader = build_schema_change_history_reader(db=db)

        first_pages = await reader.list_impact_steps(impact_ids=impact_ids, limit=1, offset=0)
        pages_past_the_end = await reader.list_impact_steps(impact_ids=impact_ids, limit=1, offset=1)

        assert {key: _describe_impact_steps(page) for key, page in first_pages.items()} == {
            staged.impact_id: (1, [(0, "direct", "would_fail", None, BUILT_IMPACT_SUMMARY, staged.schema_change_id)]),
            other_staged.impact_id: (
                1,
                [(0, "direct", "would_fail", None, BUILT_IMPACT_SUMMARY, other_staged.schema_change_id)],
            ),
            running.impact_id: (0, []),
        }
        assert {key: _describe_impact_steps(page) for key, page in pages_past_the_end.items()} == {
            staged.impact_id: (1, []),
            other_staged.impact_id: (1, []),
            running.impact_id: (0, []),
        }
        (step,) = first_pages[staged.impact_id].steps
        (other_step,) = first_pages[other_staged.impact_id].steps
        linked = await reader.list_step_schema_changes(step_ids=[step.uuid, other_step.uuid])
        assert {step_id: schema_change.uuid for step_id, schema_change in linked.items()} == {
            step.uuid: staged.schema_change_id,
            other_step.uuid: other_staged.schema_change_id,
        }

    async def test_validations_of_a_step_with_a_constraint_name_are_those_of_that_constraint_with_their_count(
        self, db: InfrahubDatabase, staged_changes_with_impacts: StagedChangesWithImpacts
    ) -> None:
        staged = staged_changes_with_impacts.staged
        other_staged = staged_changes_with_impacts.other_staged
        reader = build_schema_change_history_reader(db=db)
        steps = await reader.list_impact_steps(impact_ids=[staged.impact_id, other_staged.impact_id], limit=1, offset=0)
        (step,) = steps[staged.impact_id].steps
        (other_step,) = steps[other_staged.impact_id].steps
        step_ids = [step.uuid, other_step.uuid, UNKNOWN_STEP_ID]

        every_validation = await reader.list_validations(step_ids=step_ids, limit=10, offset=0)
        of_optional = await reader.list_validations(
            step_ids=step_ids, limit=10, offset=0, constraint_name="attribute.optional.update"
        )
        of_kind = await reader.list_validations(
            step_ids=step_ids, limit=10, offset=0, constraint_name="attribute.kind.update"
        )
        of_kind_past_the_end = await reader.list_validations(
            step_ids=step_ids, limit=10, offset=1, constraint_name="attribute.kind.update"
        )
        of_no_record = await reader.list_validations(
            step_ids=step_ids, limit=10, offset=0, constraint_name="node.parent.update"
        )

        optional_validation = (0, "attribute.optional.update", "color", "failed")
        kind_validation = (1, "attribute.kind.update", "name", "passed")
        assert {key: _describe_constraints(page) for key, page in every_validation.items()} == {
            step.uuid: (2, [optional_validation, kind_validation]),
            other_step.uuid: (2, [optional_validation, kind_validation]),
        }
        assert {key: _describe_constraints(page) for key, page in of_optional.items()} == {
            step.uuid: (1, [optional_validation]),
            other_step.uuid: (1, [optional_validation]),
        }
        assert {key: _describe_constraints(page) for key, page in of_kind.items()} == {
            step.uuid: (1, [kind_validation]),
            other_step.uuid: (1, [kind_validation]),
        }
        assert {key: _describe_constraints(page) for key, page in of_kind_past_the_end.items()} == {
            step.uuid: (1, []),
            other_step.uuid: (1, []),
        }
        assert {key: _describe_constraints(page) for key, page in of_no_record.items()} == {
            step.uuid: (0, []),
            other_step.uuid: (0, []),
        }

    async def test_migration_records_of_the_operations_of_a_staged_schema_change_are_the_planned_records_of_its_impact(
        self, db: InfrahubDatabase, staged_changes_with_impacts: StagedChangesWithImpacts
    ) -> None:
        staged = staged_changes_with_impacts.staged
        other_staged = staged_changes_with_impacts.other_staged
        running = staged_changes_with_impacts.running
        keys = [
            SchemaOperationKey(schema_change_id=staged.schema_change_id, position=position)
            for position in range(BUILT_IMPACT_NBR_OPERATIONS)
        ]
        other_key = SchemaOperationKey(schema_change_id=other_staged.schema_change_id, position=0)
        running_key = SchemaOperationKey(schema_change_id=running.schema_change_id, position=0)
        reader = build_schema_change_history_reader(db=db)

        pages = await reader.list_operation_migrations(
            operations=[*keys, other_key, running_key], limit=SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT, offset=0
        )

        color_addition = ("color", "node.attribute.add", 0, "planned")
        name_kind_update = ("name", "attribute.kind.update", 1, "planned")
        assert {key: _describe_links(page) for key, page in pages.items()} == {
            keys[0]: (1, [(*color_addition, "stated")]),
            keys[1]: (1, [(*name_kind_update, "stated")]),
            keys[2]: (1, [(*color_addition, "derived")]),
            other_key: (1, [(*color_addition, "stated")]),
            running_key: (0, []),
        }
        steps = await reader.list_impact_steps(impact_ids=[staged.impact_id], limit=1, offset=0)
        (step,) = steps[staged.impact_id].steps
        migrations = await reader.list_migrations(step_ids=[step.uuid], limit=2, offset=0)
        assert [pages[keys[0]].links[0].migration.uuid, pages[keys[1]].links[0].migration.uuid] == [
            caused.migration.uuid for caused in migrations[step.uuid].migrations
        ]
        assert [_describe_causes(causes=pages[key].links[0].causes) for key in keys] == [
            [(0, "stated"), (2, "derived")],
            [(1, "stated")],
            [(0, "stated"), (2, "derived")],
        ]

    async def test_records_of_an_impact_come_with_their_causes_in_the_order_of_the_operations(
        self, db: InfrahubDatabase, staged_changes_with_impacts: StagedChangesWithImpacts
    ) -> None:
        staged = staged_changes_with_impacts.staged
        reader = build_schema_change_history_reader(db=db)
        steps = await reader.list_impact_steps(impact_ids=[staged.impact_id], limit=1, offset=0)
        (step,) = steps[staged.impact_id].steps

        migrations = await reader.list_migrations(step_ids=[step.uuid], limit=10, offset=0)
        validations = await reader.list_validations(step_ids=[step.uuid], limit=10, offset=0)

        assert [
            (caused.migration.field_name, _describe_causes(causes=caused.causes))
            for caused in migrations[step.uuid].migrations
        ] == [("color", [(0, "stated"), (2, "derived")]), ("name", [(1, "stated")])]
        assert [
            (caused.validation.constraint_name, _describe_causes(causes=caused.causes))
            for caused in validations[step.uuid].validations
        ] == [
            ("attribute.optional.update", [(0, "stated")]),
            ("attribute.kind.update", [(1, "derived"), (2, "stated")]),
        ]


async def test_migrations_of_an_operation_list_the_records_of_its_applications_then_those_of_its_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await stage_with_completed_impact(
        db=db,
        branch=BRANCH_WITH_CHANGES,
        operations=build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS),
    )
    await store_failed_apply(db=db, branch=BRANCH_WITH_CHANGES, schema_change_id=staged.schema_change_id)
    key = SchemaOperationKey(schema_change_id=staged.schema_change_id, position=0)
    reader = build_schema_change_history_reader(db=db)

    whole_page = await reader.list_operation_migrations(operations=[key], limit=10, offset=0)
    first_page = await reader.list_operation_migrations(operations=[key], limit=1, offset=0)
    second_page = await reader.list_operation_migrations(operations=[key], limit=1, offset=1)

    applied_record = ("color", "node.attribute.add", 0, "cancelled", "stated")
    planned_record = ("color", "node.attribute.add", 0, "planned", "stated")
    assert _describe_links(whole_page[key]) == (2, [applied_record, planned_record])
    assert _describe_links(first_page[key]) == (2, [applied_record])
    assert _describe_links(second_page[key]) == (2, [planned_record])


async def test_list_places_a_staged_schema_change_at_the_time_it_was_applied_and_one_not_applied_at_its_creation(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
    applied_later = await stage_with_completed_impact(db=db, branch=BRANCH_WITH_CHANGES, operations=operations)
    loaded = await store_applied_schema_change(
        repository=repository, branch=BRANCH_WITH_CHANGES, operations=operations, version=1
    )
    applied_at = Timestamp()
    started = await repository.start_staged_apply(
        schema_change_id=applied_later.schema_change_id,
        branch=BRANCH_WITH_CHANGES,
        at=applied_at,
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )
    assert started is not None
    assert await repository.mark_staged_applied(
        application_id=started.application_id,
        version=2,
        parent_id=loaded.schema_change_id,
        applied_at=applied_at,
        user_id=STAGING_USER_ID,
    )
    not_applied = await stage_with_completed_impact(db=db, branch=BRANCH_WITH_CHANGES, operations=operations)

    page = await build_schema_change_history_reader(db=db).list_schema_changes(
        branch=BRANCH_WITH_CHANGES, limit=10, offset=0
    )

    assert _ids(page) == [not_applied.schema_change_id, applied_later.schema_change_id, loaded.schema_change_id]
