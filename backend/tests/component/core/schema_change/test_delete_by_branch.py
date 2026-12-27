from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeMigrationStatus,
    SchemaChangeRecordLabel,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
)
from infrahub.core.schema_change.factory import build_before_merge_result_repository, build_schema_change_repository
from infrahub.core.schema_change.queries.branch_deletion import SchemaChangeDeleteByBranchQuery
from infrahub.core.timestamp import Timestamp
from tests.adapters.log import FakeLogger
from tests.component.core.schema_change.before_merge.helpers import result_with_data_validation
from tests.component.core.schema_change.helpers import (
    BUILT_IMPACT_NBR_OPERATIONS,
    NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE,
    NBR_RECORDS_OF_A_FAILED_APPLY,
    MigrationRecordSeed,
    StepSeed,
    ValidationRecordSeed,
    apply_record_ids,
    build_direct_planned_step,
    build_planned_step_of_built_change,
    seed_application_with_steps,
    seed_impact_with_steps,
    stage_with_completed_impact,
    staged_record_ids,
    store_applied_rebase,
    store_applied_schema_change,
    store_failed_apply,
)
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema_change import (
    SEEDED_SUMMARY,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChangeHistory,
    StoredSchemaChangeRecord,
    attribute_migration,
    build_seeded_operations,
    count_schema_change_record_edges_to_root,
    count_schema_change_records,
    count_schema_operation_migration_links,
    derived_cause,
    read_branch_schema_change_records,
    read_schema_change_records,
    seed_schema_change_history,
    stated_cause,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.component.core.schema_change.helpers import SeededStepParent
    from tests.helpers.schema_change import SeededSchemaChange, StoredSchemaChangeRecord

MAIN = "main"
DELETED_BRANCH = "branch-to-delete"
OTHER_BRANCH = "branch-to-keep"
MAIN_CHANGES = (SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED)
OTHER_BRANCH_CHANGES = (SchemaChangeStatus.APPLIED, SchemaChangeStatus.FAILED)
BATCH_SIZE = 5
NBR_DELETED_BRANCH_CHANGES = 2 * BATCH_SIZE + 1
"""Two full batches and one more schema change, so that the deletion needs a third, partial batch."""

DELETION_LOG = f"Deleted {NBR_DELETED_BRANCH_CHANGES} schema change(s) of branch '{DELETED_BRANCH}' with their records"

FAILED_POSITION = 2
NBR_OPERATIONS = 3
MIGRATIONS = (
    MigrationSeed(
        migration=attribute_migration(
            causes=[
                stated_cause(position=0),
                derived_cause(position=2),
            ]
        ),
        status=SchemaChangeMigrationStatus.APPLIED,
        nbr_migrations_executed=1,
    ),
    MigrationSeed(
        migration=attribute_migration(
            migration_name="attribute.kind.update",
            field_name="name",
            causes=[stated_cause(position=1)],
        )
    ),
)
NBR_LINKS_OF_A_SCHEMA_CHANGE = 3


@dataclass(frozen=True)
class DeletionContext:
    history: SeededSchemaChangeHistory
    main_parent_id: str
    records_before: dict[str, dict[str, StoredSchemaChangeRecord]]
    """The records of each branch before the deletion, by UUID."""

    deleter: BranchDataDeleter
    log: FakeLogger


def _labels(records: dict[str, StoredSchemaChangeRecord]) -> Counter[tuple[str, ...]]:
    return Counter(record.labels for record in records.values())


def _expected_labels(nbr_schema_changes: int) -> Counter[tuple[str, ...]]:
    return Counter(
        {
            (SchemaChangeRecordLabel.SCHEMA_CHANGE.value,): nbr_schema_changes,
            (SchemaChangeRecordLabel.OPERATION.value,): nbr_schema_changes * NBR_OPERATIONS,
            (SchemaChangeRecordLabel.APPLICATION.value,): nbr_schema_changes,
            (SchemaChangeRecordLabel.STEP.value,): nbr_schema_changes,
            (SchemaChangeRecordLabel.MIGRATION.value,): nbr_schema_changes * len(MIGRATIONS),
        }
    )


class TestDeleteSchemaChangesByBranch:
    """Deletes the schema change records of one branch in batches, and leaves those of the other branches.

    The methods run in the order they are defined; the deletion happens in the second one.
    """

    @pytest.fixture(scope="class")
    async def context(self, db: InfrahubDatabase, empty_database_scope_class: None) -> DeletionContext:
        main_history = await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=MAIN,
                    changes=MAIN_CHANGES,
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                )
            ],
        )
        main_parent_id = main_history.applied_on_branch(MAIN)[-1].id
        deleted_branch_changes = [SchemaChangeStatus.APPLIED] * NBR_DELETED_BRANCH_CHANGES
        deleted_branch_changes[FAILED_POSITION] = SchemaChangeStatus.FAILED
        branch_history = await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=DELETED_BRANCH,
                    changes=deleted_branch_changes,
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                    first_version=3,
                    first_parent_id=main_parent_id,
                ),
                BranchHistorySeed(
                    branch=OTHER_BRANCH,
                    changes=OTHER_BRANCH_CHANGES,
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                    first_version=3,
                    first_parent_id=main_parent_id,
                ),
            ],
        )
        log = FakeLogger()
        return DeletionContext(
            history=SeededSchemaChangeHistory(
                schema_changes=main_history.schema_changes + branch_history.schema_changes
            ),
            main_parent_id=main_parent_id,
            records_before={
                branch: await read_branch_schema_change_records(db=db, branch=branch)
                for branch in (MAIN, DELETED_BRANCH, OTHER_BRANCH)
            },
            deleter=BranchDataDeleter(
                db=db,
                batch_size=BATCH_SIZE,
                schema_change_records=build_schema_change_repository(db=db),
                log=log,
            ),
            log=log,
        )

    async def test_records_before_the_deletion_are_the_seeded_ones(
        self, db: InfrahubDatabase, context: DeletionContext
    ) -> None:
        for branch, nbr_schema_changes in (
            (MAIN, len(MAIN_CHANGES)),
            (DELETED_BRANCH, NBR_DELETED_BRANCH_CHANGES),
            (OTHER_BRANCH, len(OTHER_BRANCH_CHANGES)),
        ):
            records = context.records_before[branch]
            assert _labels(records) == _expected_labels(nbr_schema_changes)
            assert {
                uuid
                for uuid, record in records.items()
                if record.labels == (SchemaChangeRecordLabel.SCHEMA_CHANGE.value,)
            } == {change.id for change in context.history.on_branch(branch)}

        deleted_branch_records = context.records_before[DELETED_BRANCH]
        failed_change = context.history.on_branch(DELETED_BRANCH)[FAILED_POSITION]
        assert deleted_branch_records[failed_change.id].properties["status"] == SchemaChangeStatus.FAILED.value
        first_change = context.history.on_branch(DELETED_BRANCH)[0]
        assert deleted_branch_records[first_change.id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value) == [
            context.main_parent_id
        ]
        assert await count_schema_change_record_edges_to_root(db=db) == 0
        assert await count_schema_operation_migration_links(db=db) == NBR_LINKS_OF_A_SCHEMA_CHANGE * (
            len(MAIN_CHANGES) + NBR_DELETED_BRANCH_CHANGES + len(OTHER_BRANCH_CHANGES)
        )

    async def test_deletion_removes_every_record_of_the_branch(
        self, db: InfrahubDatabase, context: DeletionContext
    ) -> None:
        edges_removed = await context.deleter.delete_branch_data(branch_name=DELETED_BRANCH)

        assert edges_removed == 0
        assert context.log.info_logs == [DELETION_LOG]
        assert await read_branch_schema_change_records(db=db, branch=DELETED_BRANCH) == {}
        assert await count_schema_change_records(db=db, uuids=list(context.records_before[DELETED_BRANCH])) == 0
        assert await count_schema_change_records(db=db) == len(context.records_before[MAIN]) + len(
            context.records_before[OTHER_BRANCH]
        )
        assert await count_schema_operation_migration_links(db=db) == NBR_LINKS_OF_A_SCHEMA_CHANGE * (
            len(MAIN_CHANGES) + len(OTHER_BRANCH_CHANGES)
        )

    async def test_records_of_main_and_of_the_other_branch_are_unchanged(
        self, db: InfrahubDatabase, context: DeletionContext
    ) -> None:
        assert await read_branch_schema_change_records(db=db, branch=MAIN) == context.records_before[MAIN]
        assert (
            await read_branch_schema_change_records(db=db, branch=OTHER_BRANCH) == context.records_before[OTHER_BRANCH]
        )

    async def test_second_deletion_deletes_nothing(self, db: InfrahubDatabase, context: DeletionContext) -> None:
        edges_removed = await context.deleter.delete_branch_data(branch_name=DELETED_BRANCH)

        assert edges_removed == 0
        assert context.log.info_logs == [DELETION_LOG]
        assert await read_branch_schema_change_records(db=db, branch=MAIN) == context.records_before[MAIN]
        assert (
            await read_branch_schema_change_records(db=db, branch=OTHER_BRANCH) == context.records_before[OTHER_BRANCH]
        )


STEP_BATCH_SIZE = 2
"""Fewer than the steps of a seeded merge and than the records of a seeded step, so each deletion ends on a partial batch."""

LEFT_OUT_OPERATIONS = (
    '[{"position": 0, "operation": {"operation_type": "element_property", "kind": "TestCar", '
    '"section": "attributes", "element_name": "color", "property_name": "label", "value": "Color 0"}, '
    '"reason": "already_exists_on_default_branch"}]'
)


@dataclass(frozen=True)
class StepDeletionContext:
    history: SeededSchemaChangeHistory
    unapplied_merge: SeededStepParent
    """A merge of the deleted branch that was rolled back after its final check."""

    applied_merge: SeededStepParent
    """A merge of the deleted branch whose last step is skipped and linked to a schema change of that branch."""

    applied_rebase: SeededStepParent
    """A rebase of the deleted branch with a step of the default branch and a step of the branch."""

    impact: SeededStepParent
    other_branch_merge: SeededStepParent
    other_branch_rebase: SeededStepParent
    other_branch_impact: SeededStepParent
    records_before: dict[str, StoredSchemaChangeRecord]
    """Every record of every branch before the deletion, by UUID."""


@dataclass(frozen=True)
class LoadRecordIds:
    """The records that the loads of some schema changes stored, without the schema changes and their operations."""

    applications: set[str]
    steps: set[str]
    migrations: set[str]

    @property
    def all(self) -> set[str]:
        return self.applications | self.steps | self.migrations


def _load_record_ids(
    records: dict[str, StoredSchemaChangeRecord], schema_changes: Sequence[SeededSchemaChange]
) -> LoadRecordIds:
    applications = {schema_change.application_id for schema_change in schema_changes}
    steps = {
        step_id
        for application_id in applications
        for step_id in records[application_id].peers("SCHEMA_APPLICATION_HAS_STEP")
    }
    migrations = {
        migration_id for step_id in steps for migration_id in records[step_id].peers("SCHEMA_STEP_HAS_MIGRATION")
    }
    return LoadRecordIds(applications=applications, steps=steps, migrations=migrations)


def _schema_change_and_operation_ids(
    records: dict[str, StoredSchemaChangeRecord], schema_changes: Sequence[SeededSchemaChange]
) -> set[str]:
    ids = {schema_change.id for schema_change in schema_changes}
    for schema_change in schema_changes:
        ids.update(records[schema_change.id].peers("SCHEMA_CHANGE_HAS_OPERATION"))
    return ids


def _schema_changes_linked_to_step(records: dict[str, StoredSchemaChangeRecord], step_id: str) -> list[str]:
    return [uuid for uuid, record in records.items() if step_id in record.peers("SCHEMA_CHANGE_HAS_STEP")]


class TestDeleteStepRecordsByBranch:
    """Deletes what a branch loaded, its merge that was not applied, its rebase and its impact, and keeps its applied merge.

    The methods run in the order they are defined; the deletion happens in the second one.
    """

    @pytest.fixture(scope="class")
    async def context(self, db: InfrahubDatabase, empty_database_scope_class: None) -> StepDeletionContext:
        main_history = await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=MAIN,
                    changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                )
            ],
        )
        main_1, main_2, main_copy = main_history.on_branch(MAIN)
        branch_history = await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=DELETED_BRANCH,
                    changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                    first_version=3,
                    first_parent_id=main_2.id,
                ),
                BranchHistorySeed(
                    branch=OTHER_BRANCH,
                    changes=[SchemaChangeStatus.APPLIED],
                    nbr_operations=NBR_OPERATIONS,
                    migrations=MIGRATIONS,
                    first_version=3,
                    first_parent_id=main_2.id,
                ),
            ],
        )
        deleted_1, deleted_2 = branch_history.on_branch(DELETED_BRANCH)
        (other_1,) = branch_history.on_branch(OTHER_BRANCH)

        unapplied_merge_at = Timestamp()
        unapplied_merge = await seed_application_with_steps(
            db=db,
            branch=MAIN,
            application_type="merge",
            status="rolled_back",
            at=unapplied_merge_at,
            source_branch=DELETED_BRANCH,
            error=f"Failed to merge branch '{DELETED_BRANCH}'",
            steps=[
                StepSeed(
                    direction="default_on_branch",
                    status="rolled_back",
                    schema_change_id=main_2.id,
                    at=unapplied_merge_at.add(minutes=1),
                    migrations=[
                        MigrationRecordSeed(field_name="color", status="rolled_back", causes=((0, "stated"),)),
                        MigrationRecordSeed(field_name="name", status="rolled_back", causes=((1, "derived"),)),
                    ],
                ),
                StepSeed(
                    direction="branch_on_default",
                    status="rolled_back",
                    schema_change_id=deleted_1.id,
                    at=unapplied_merge_at.add(minutes=2),
                    migrations=[
                        MigrationRecordSeed(field_name="color", status="rolled_back", causes=((0, "stated"),)),
                        MigrationRecordSeed(field_name="name", status="rolled_back", causes=((1, "stated"),)),
                        MigrationRecordSeed(field_name="description", status="rolled_back", causes=((2, "derived"),)),
                    ],
                ),
                StepSeed(
                    direction="branch_on_default",
                    status="rolled_back",
                    schema_change_id=deleted_2.id,
                    at=unapplied_merge_at.add(minutes=3),
                ),
            ],
            final_validations=[
                ValidationRecordSeed(field_name="color"),
                ValidationRecordSeed(field_name="name", result="failed"),
                ValidationRecordSeed(field_name="description"),
            ],
        )
        applied_merge_at = unapplied_merge_at.add(minutes=10)
        applied_merge = await seed_application_with_steps(
            db=db,
            branch=MAIN,
            application_type="merge",
            status="applied",
            at=applied_merge_at,
            source_branch=DELETED_BRANCH,
            steps=[
                StepSeed(
                    direction="default_on_branch",
                    status="applied",
                    schema_change_id=main_1.id,
                    at=applied_merge_at.add(minutes=1),
                    migrations=[MigrationRecordSeed(field_name="color", status="applied", causes=((0, "stated"),))],
                ),
                StepSeed(
                    direction="branch_on_default",
                    status="applied",
                    schema_change_id=main_copy.id,
                    source_schema_change_id=deleted_1.id,
                    at=applied_merge_at.add(minutes=2),
                    migrations=[MigrationRecordSeed(field_name="name", status="applied", causes=((0, "stated"),))],
                ),
                StepSeed(
                    direction="branch_on_default",
                    status="skipped",
                    schema_change_id=deleted_2.id,
                    left_out_operations=LEFT_OUT_OPERATIONS,
                ),
            ],
            final_validations=[ValidationRecordSeed(field_name="color")],
        )
        applied_rebase, other_branch_rebase = [
            await seed_application_with_steps(
                db=db,
                branch=branch,
                application_type="rebase",
                status="applied",
                at=applied_merge_at.add(minutes=15),
                source_branch=MAIN,
                branched_from=unapplied_merge_at,
                steps=[
                    StepSeed(
                        direction=direction,
                        status="applied",
                        schema_change_id=schema_change.id,
                        at=applied_merge_at.add(minutes=15, seconds=position),
                        migrations=[MigrationRecordSeed(field_name="color", status="applied", causes=((0, "stated"),))],
                        validations=[ValidationRecordSeed(field_name="color")],
                    )
                    for position, (direction, schema_change) in enumerate(
                        (("default_on_branch", main_2), ("branch_on_default", branch_change)), start=1
                    )
                ],
                final_validations=[ValidationRecordSeed(field_name="color"), ValidationRecordSeed(field_name="name")],
            )
            for branch, branch_change in ((DELETED_BRANCH, deleted_1), (OTHER_BRANCH, other_1))
        ]
        impact = await seed_impact_with_steps(
            db=db,
            branch=DELETED_BRANCH,
            calculated_at=applied_merge_at.add(minutes=20),
            branched_from=main_2.at,
            steps=[
                StepSeed(
                    direction="branch_on_default",
                    status="passes",
                    schema_change_id=deleted_1.id,
                    migrations=[
                        MigrationRecordSeed(field_name="color", status="planned", causes=((0, "stated"),)),
                        MigrationRecordSeed(field_name="name", status="planned", causes=((1, "derived"),)),
                        MigrationRecordSeed(field_name="description", status="planned", causes=((2, "stated"),)),
                    ],
                    validations=[
                        ValidationRecordSeed(field_name="color", causes=((0, "stated"),)),
                        ValidationRecordSeed(field_name="name", causes=((1, "derived"),)),
                    ],
                ),
                StepSeed(
                    direction="branch_on_default",
                    status="would_fail",
                    schema_change_id=deleted_2.id,
                    migrations=[MigrationRecordSeed(field_name="color", status="planned", causes=((0, "stated"),))],
                    validations=[
                        ValidationRecordSeed(field_name="color", result="failed", causes=((0, "stated"),)),
                        ValidationRecordSeed(field_name="name", causes=((1, "stated"),)),
                        ValidationRecordSeed(field_name="description", result="error", causes=((2, "derived"),)),
                    ],
                ),
            ],
        )
        other_branch_merge = await seed_application_with_steps(
            db=db,
            branch=MAIN,
            application_type="merge",
            status="refused",
            at=applied_merge_at.add(minutes=30),
            source_branch=OTHER_BRANCH,
            error="The schema change 00003_testcar_color_update_and_2_more cannot be applied",
            steps=[StepSeed(direction="branch_on_default", status="not_reached", schema_change_id=other_1.id)],
        )
        other_branch_impact = await seed_impact_with_steps(
            db=db,
            branch=OTHER_BRANCH,
            calculated_at=applied_merge_at.add(minutes=40),
            branched_from=main_2.at,
            steps=[
                StepSeed(
                    direction="branch_on_default",
                    status="would_fail",
                    schema_change_id=other_1.id,
                    migrations=[MigrationRecordSeed(field_name="color", status="planned", causes=((0, "stated"),))],
                    validations=[ValidationRecordSeed(field_name="color", result="failed", causes=((0, "stated"),))],
                )
            ],
        )
        return StepDeletionContext(
            history=SeededSchemaChangeHistory(
                schema_changes=main_history.schema_changes + branch_history.schema_changes
            ),
            unapplied_merge=unapplied_merge,
            applied_merge=applied_merge,
            applied_rebase=applied_rebase,
            impact=impact,
            other_branch_merge=other_branch_merge,
            other_branch_rebase=other_branch_rebase,
            other_branch_impact=other_branch_impact,
            records_before=await read_schema_change_records(db=db),
        )

    async def test_seeded_merges_and_impacts_are_stored_with_their_steps_and_records(
        self, context: StepDeletionContext
    ) -> None:
        records = context.records_before
        deleted_2 = context.history.on_branch(DELETED_BRANCH)[1]

        assert {
            name: Counter(records[uuid].label for uuid in parent.record_ids)
            for name, parent in (
                ("unapplied_merge", context.unapplied_merge),
                ("applied_merge", context.applied_merge),
                ("applied_rebase", context.applied_rebase),
                ("impact", context.impact),
                ("other_branch_merge", context.other_branch_merge),
                ("other_branch_rebase", context.other_branch_rebase),
                ("other_branch_impact", context.other_branch_impact),
            )
        } == {
            "unapplied_merge": Counter(
                {
                    "SchemaChangeApplication": 1,
                    "SchemaChangeStep": 3,
                    "SchemaChangeMigration": 5,
                    "SchemaChangeValidation": 3,
                }
            ),
            "applied_merge": Counter(
                {
                    "SchemaChangeApplication": 1,
                    "SchemaChangeStep": 3,
                    "SchemaChangeMigration": 2,
                    "SchemaChangeValidation": 1,
                }
            ),
            "applied_rebase": Counter(
                {
                    "SchemaChangeApplication": 1,
                    "SchemaChangeStep": 2,
                    "SchemaChangeMigration": 2,
                    "SchemaChangeValidation": 4,
                }
            ),
            "impact": Counter(
                {
                    "SchemaChangeImpact": 1,
                    "SchemaChangeStep": 2,
                    "SchemaChangeMigration": 4,
                    "SchemaChangeValidation": 5,
                }
            ),
            "other_branch_merge": Counter({"SchemaChangeApplication": 1, "SchemaChangeStep": 1}),
            "other_branch_rebase": Counter(
                {
                    "SchemaChangeApplication": 1,
                    "SchemaChangeStep": 2,
                    "SchemaChangeMigration": 2,
                    "SchemaChangeValidation": 4,
                }
            ),
            "other_branch_impact": Counter(
                {
                    "SchemaChangeImpact": 1,
                    "SchemaChangeStep": 1,
                    "SchemaChangeMigration": 1,
                    "SchemaChangeValidation": 1,
                }
            ),
        }
        assert _schema_changes_linked_to_step(records=records, step_id=context.applied_merge.steps[2].id) == [
            deleted_2.id
        ]
        assert sum(len(record.causes("SCHEMA_OPERATION_CAUSED_VALIDATION")) for record in records.values()) == 6

    async def test_deletion_starts_from_the_index_of_each_branch_property_of_an_application(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        await refresh_planner_statistics(db=db)

        plan_operators = await explain_plan_operators(
            db=db,
            query=await SchemaChangeDeleteByBranchQuery.init(
                db=db, branch_name=DELETED_BRANCH, batch_size=STEP_BATCH_SIZE
            ),
        )

        operator_types = [operator.partition(": ")[0] for operator in plan_operators]
        for branch_property in ("target_branch", "source_branch"):
            assert [
                operator
                for operator in plan_operators
                if "IndexSeek" in operator.partition(": ")[0]
                and f"SchemaChangeApplication({branch_property})" in operator
            ] != [], plan_operators
        assert [
            operator_type
            for operator_type in operator_types
            if operator_type.startswith(("AllNodesScan", "AllRelationshipsScan", "NodeByLabelScan"))
        ] == [], plan_operators

    async def test_deletion_removes_the_schema_changes_of_the_branch_with_their_operations(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        deleted_ids = _schema_change_and_operation_ids(
            records=context.records_before, schema_changes=context.history.on_branch(DELETED_BRANCH)
        )
        assert len(deleted_ids) == 2 + 2 * NBR_OPERATIONS

        nbr_deleted = await build_schema_change_repository(db=db).delete_branch_schema_changes(
            branch=DELETED_BRANCH, batch_size=STEP_BATCH_SIZE
        )

        assert nbr_deleted == 2
        records = await read_schema_change_records(db=db)
        assert sorted(deleted_ids.intersection(records)) == []

    async def test_deletion_removes_the_loads_of_the_branch_with_their_steps_and_migration_records(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        loads = _load_record_ids(
            records=context.records_before, schema_changes=context.history.on_branch(DELETED_BRANCH)
        )
        assert (len(loads.applications), len(loads.steps), len(loads.migrations)) == (2, 2, 2 * len(MIGRATIONS))

        records = await read_schema_change_records(db=db)

        assert sorted(loads.all.intersection(records)) == []

    async def test_deletion_removes_the_merge_that_was_not_applied_with_its_steps_and_records(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert sorted(context.unapplied_merge.record_ids.intersection(records)) == []

    async def test_deletion_removes_the_applied_rebase_of_the_branch_with_its_steps_and_records(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert sorted(context.applied_rebase.record_ids.intersection(records)) == []

    async def test_deletion_removes_the_impact_of_the_branch_with_its_steps_and_records(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert sorted(context.impact.record_ids.intersection(records)) == []

    async def test_applied_merge_keeps_its_records_and_its_skipped_step_keeps_what_it_read(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        deleted_2 = context.history.on_branch(DELETED_BRANCH)[1]
        skipped_step_id = context.applied_merge.steps[2].id

        records = await read_schema_change_records(db=db)

        assert {uuid: records.get(uuid) for uuid in context.applied_merge.record_ids} == {
            uuid: context.records_before[uuid] for uuid in context.applied_merge.record_ids
        }
        skipped_step = records[skipped_step_id].properties
        assert {
            key: skipped_step[key] for key in ("status", "summary", "source_schema_change_id", "left_out_operations")
        } == {
            "status": "skipped",
            "summary": SEEDED_SUMMARY,
            "source_schema_change_id": deleted_2.id,
            "left_out_operations": LEFT_OUT_OPERATIONS,
        }
        assert _schema_changes_linked_to_step(records=records, step_id=skipped_step_id) == []

    async def test_records_of_the_default_branch_and_of_the_other_branch_are_kept(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        before = context.records_before
        kept_schema_changes = [*context.history.on_branch(MAIN), *context.history.on_branch(OTHER_BRANCH)]
        kept_ids = (
            _schema_change_and_operation_ids(records=before, schema_changes=kept_schema_changes)
            | _load_record_ids(records=before, schema_changes=kept_schema_changes).all
            | context.other_branch_merge.record_ids
            | context.other_branch_rebase.record_ids
            | context.other_branch_impact.record_ids
        )

        records = await read_schema_change_records(db=db)

        assert sorted(kept_ids.difference(records)) == []
        deleted_ids = set(before).difference(records)
        assert records == {
            uuid: replace(record, edges=tuple(edge for edge in record.edges if edge[1] not in deleted_ids))
            for uuid, record in before.items()
            if uuid not in deleted_ids
        }

    async def test_second_deletion_of_the_step_records_deletes_nothing(
        self, db: InfrahubDatabase, context: StepDeletionContext
    ) -> None:
        records_before = await read_schema_change_records(db=db)

        nbr_deleted = await build_schema_change_repository(db=db).delete_branch_schema_changes(
            branch=DELETED_BRANCH, batch_size=STEP_BATCH_SIZE
        )

        assert nbr_deleted == 0
        assert await read_schema_change_records(db=db) == records_before


@dataclass(frozen=True)
class StagedDeletionContext:
    deleted_record_ids: list[str]
    """The staged change of the deleted branch, its operations, its impact and a failed apply of it, each with its step and records."""

    kept_before: dict[str, StoredSchemaChangeRecord]
    """The same records of the branch that is kept, before the deletion."""


class TestDeleteStagedSchemaChangeByBranch:
    """Deletes a branch that holds a staged schema change with a completed impact; the fixture does the deletion."""

    @pytest.fixture(scope="class")
    async def context(self, db: InfrahubDatabase, empty_database_scope_class: None) -> StagedDeletionContext:
        operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
        deleted = await stage_with_completed_impact(db=db, branch=DELETED_BRANCH, operations=operations)
        deleted_apply = await store_failed_apply(
            db=db, branch=DELETED_BRANCH, schema_change_id=deleted.schema_change_id
        )
        kept = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH, operations=operations)
        kept_apply = await store_failed_apply(db=db, branch=OTHER_BRANCH, schema_change_id=kept.schema_change_id)
        records = await read_schema_change_records(db=db)
        deleter = BranchDataDeleter(
            db=db,
            batch_size=STEP_BATCH_SIZE,
            schema_change_records=build_schema_change_repository(db=db),
            log=FakeLogger(),
        )
        await deleter.delete_branch_data(branch_name=DELETED_BRANCH)
        return StagedDeletionContext(
            deleted_record_ids=[
                *staged_record_ids(records=records, staged=deleted),
                *apply_record_ids(records=records, started=deleted_apply),
            ],
            kept_before={
                record_id: records[record_id]
                for record_id in [
                    *staged_record_ids(records=records, staged=kept),
                    *apply_record_ids(records=records, started=kept_apply),
                ]
            },
        )

    async def test_deletion_removes_the_staged_change_with_its_operations_and_its_impact_with_its_step_and_records(
        self, db: InfrahubDatabase, context: StagedDeletionContext
    ) -> None:
        assert (
            len(context.deleted_record_ids) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE + NBR_RECORDS_OF_A_FAILED_APPLY
        )
        assert await count_schema_change_records(db=db, uuids=context.deleted_record_ids) == 0

    async def test_deletion_keeps_the_staged_change_and_the_impact_of_another_branch(
        self, db: InfrahubDatabase, context: StagedDeletionContext
    ) -> None:
        assert len(context.kept_before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE + NBR_RECORDS_OF_A_FAILED_APPLY
        assert await read_schema_change_records(db=db) == context.kept_before


async def test_deletion_of_a_rebased_branch_deletes_the_schema_changes_that_its_rebase_owns_and_keeps_the_others(
    db: InfrahubDatabase, empty_database: None
) -> None:
    operations = build_seeded_operations(nbr_operations=1)
    change = await store_applied_schema_change(
        repository=build_schema_change_repository(db=db), branch=MAIN, operations=operations, version=1
    )
    step = replace(
        build_direct_planned_step(schema_change_id=change.schema_change_id, operations=operations),
        direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
    )
    rebase_at = Timestamp()

    async def rebase(branch: str) -> dict[str, StoredSchemaChangeRecord]:
        await store_applied_rebase(
            db=db,
            default_branch=MAIN,
            branch=branch,
            branched_from=rebase_at.subtract(hours=1),
            at=rebase_at,
            steps=[
                step,
                *(
                    build_planned_step_of_built_change(
                        direction=direction, operations=build_seeded_operations(nbr_operations=NBR_OPERATIONS)
                    )
                    for direction in (
                        SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                        SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                    )
                ),
            ],
        )
        return await read_schema_change_records(db=db)

    before_rebase = await rebase(branch=OTHER_BRANCH)
    after_rebase = await rebase(branch=DELETED_BRANCH)
    assert Counter(after_rebase[uuid].label for uuid in after_rebase.keys() - before_rebase.keys()) == Counter(
        {
            "SchemaChangeApplication": 1,
            "SchemaChangeStep": 3,
            "SchemaChangeMigration": 3,
            "SchemaChangeValidation": 4,
            "SchemaChange": 2,
            "SchemaChangeOperation": 2 * NBR_OPERATIONS,
        }
    )

    await BranchDataDeleter(
        db=db,
        batch_size=STEP_BATCH_SIZE,
        schema_change_records=build_schema_change_repository(db=db),
        log=FakeLogger(),
    ).delete_branch_data(branch_name=DELETED_BRANCH)

    assert await read_schema_change_records(db=db) == before_rebase


async def test_deletion_removes_only_the_data_validations_of_the_deleted_branch(
    db: InfrahubDatabase, car_person_schema: SchemaBranch
) -> None:
    repository = build_before_merge_result_repository(db=db)
    builder = BeforeMergeRecordBuilder()
    deleted = await create_branch(db=db, branch_name=DELETED_BRANCH)
    kept = await create_branch(db=db, branch_name=OTHER_BRANCH)
    first = builder.build(
        result=result_with_data_validation(branch=deleted, schema=car_person_schema), user_id=SYSTEM_USER_ID
    )
    second = builder.build(
        result=result_with_data_validation(branch=kept, schema=car_person_schema), user_id=SYSTEM_USER_ID
    )
    await repository.store_done(branch=deleted.name, records=first)
    await repository.store_done(branch=kept.name, records=second)
    before = await read_schema_change_records(db=db)
    deleted_ids = {first.impact.uuid, first.data_validations[0].uuid}
    kept_ids = {second.impact.uuid, second.data_validations[0].uuid}
    assert before.keys() == deleted_ids | kept_ids

    await build_schema_change_repository(db=db).delete_branch_schema_changes(
        branch=deleted.name, batch_size=STEP_BATCH_SIZE
    )

    assert await read_schema_change_records(db=db) == {key: before[key] for key in kept_ids}
