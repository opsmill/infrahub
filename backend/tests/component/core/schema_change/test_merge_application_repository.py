from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID, SchemaPathType
from infrahub.core.path import SchemaPath
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeLeftOutReason,
    SchemaChangeMigrationStatus,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import (
    build_merge_application_repository,
    build_rebase_application_repository,
    build_schema_change_history_reader,
    build_schema_change_repository,
    build_schema_change_version_resolver,
)
from infrahub.core.schema_change.history_reader import SchemaOperationKey
from infrahub.core.schema_change.merge_application_repository import MergeApplicationQuery, SchemaChangeCopy
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.planner import LeftOutOperation, PlannedStep, StoredSchemaChange
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import QueryError
from tests.component.core.schema_change.helpers import (
    build_planned_step_of_built_change,
    set_schema_change_status,
    store_applied_rebase,
    store_applied_schema_change,
)
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema_change import (
    BranchHistorySeed,
    attribute_migration,
    derived_cause,
    read_schema_change_records,
    seed_schema_change_history,
    stated_cause,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema_change.merge_application_repository import CreatedMergeApplication
    from infrahub.database import InfrahubDatabase
    from tests.helpers.schema_change import StoredSchemaChangeRecord

MAIN = "main"
BRANCH = "branch-1"
OTHER_BRANCH = "branch-2"
USER_ID = "17d6a0c4-2b8e-4f1a-9c3d-5e7f9a1b3c5d"
MISSING_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
BRANCHED_FROM = Timestamp("2026-12-06T09:00:00.000000Z")
MERGE_AT = Timestamp("2026-12-07T10:00:00.000000Z")
FIRST_STEP_AT = Timestamp("2026-12-07T10:00:01.000000Z")
SECOND_STEP_AT = Timestamp("2026-12-07T10:00:02.000000Z")
THIRD_STEP_AT = Timestamp("2026-12-07T10:00:03.000000Z")
REFUSAL = "Schema change 'testcar_model_update' (version 3): attribute.optional.update failed for 2 objects"
FAILURE = "Failed to merge branch 'branch-1'"
MIGRATION_ERROR = "Unable to convert the value of 2 nodes"
QUERY_ERROR = r"^\s+Unable to execute the CYPHER query\.\n"
"""The start of the text of a `QueryError`; the rest holds the text of the query and its parameters."""
ATLANTA_ID = "18a2cd60-1111-4a6b-9c3d-2e4f6a8b0c1d"
BOSTON_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
HAS_STEP = "SCHEMA_CHANGE_HAS_STEP"
APPLICATION_HAS_STEP = "SCHEMA_APPLICATION_HAS_STEP"
HAS_MIGRATION = "SCHEMA_STEP_HAS_MIGRATION"
HAS_VALIDATION = "SCHEMA_STEP_HAS_VALIDATION"
APPLICATION_HAS_VALIDATION = "SCHEMA_APPLICATION_HAS_VALIDATION"
HAS_OPERATION = "SCHEMA_CHANGE_HAS_OPERATION"
HAS_PARENT = "SCHEMA_CHANGE_HAS_PARENT"
OWNS_SCHEMA_CHANGE = "SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE"
CAUSED_MIGRATION = "SCHEMA_OPERATION_CAUSED_MIGRATION"
CAUSED_VALIDATION = "SCHEMA_OPERATION_CAUSED_VALIDATION"


def set_model_property(*, element_name: str, property_name: str, value: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_PROPERTY,
        kind="TestCar",
        section=SchemaOperationSection.ATTRIBUTES,
        element_name=element_name,
        property_name=property_name,
        value=value,
    )


REMOVE_COLOR = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind="TestCar",
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="color",
)
REMOVE_NBR_SEATS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind="TestCar",
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="nbr_seats",
)
SET_CAR_LABEL = SchemaOperation(
    operation_type=SchemaOperationType.NODE_PROPERTY, kind="TestCar", property_name="label", value="Car"
)
MODEL_OPERATIONS = (
    set_model_property(element_name="model", property_name="label", value="Model"),
    REMOVE_COLOR,
    set_model_property(element_name="model", property_name="description", value="The model of the car"),
)
"""The operations of the first schema change of the branch, which names the attribute `model`."""


@dataclass(frozen=True)
class StoredChange:
    """An applied schema change stored for a test, with the step of its load."""

    stored: StoredSchemaChange
    load_step_id: str

    @property
    def id(self) -> str:
        return self.stored.schema_change_id


async def store_change(
    *, db: InfrahubDatabase, branch: str, operations: Sequence[SchemaOperation], version: int, parent_id: str | None
) -> StoredChange:
    created = await store_applied_schema_change(
        repository=build_schema_change_repository(db=db),
        branch=branch,
        operations=operations,
        version=version,
        parent_id=parent_id,
    )
    records = await read_schema_change_records(db=db)
    return StoredChange(
        stored=StoredSchemaChange(
            schema_change_id=created.schema_change_id,
            version=version,
            applied_at=Timestamp(str(records[created.schema_change_id].properties["applied_at"])),
            summary=str(records[created.schema_change_id].properties["summary"]),
            source=SchemaChangeSource.USER,
            operations=tuple(operations),
        ),
        load_step_id=created.step_id,
    )


def planned_step(
    *,
    change: StoredChange,
    direction: SchemaChangeStepDirection,
    applied: Sequence[tuple[int, SchemaOperation]],
    left_out: Sequence[LeftOutOperation] = (),
) -> PlannedStep:
    """Return a planned step that applies these operations, each given with its stored position."""
    return PlannedStep(
        direction=direction,
        schema_change=change.stored,
        operations=tuple(operation for _, operation in applied),
        operation_positions=tuple(position for position, _ in applied),
        left_out=tuple(left_out),
        origin_schema=None,
        candidate=None,
        last_schema=None,
        replaced_constraints=frozenset(),
        refusal=None,
        checked=True,
        saves_schema=direction == SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
    )


def whole_step(*, change: StoredChange, direction: SchemaChangeStepDirection) -> PlannedStep:
    """Return a planned step that applies every operation of its schema change under its stored names."""
    return planned_step(change=change, direction=direction, applied=list(enumerate(change.stored.operations)))


def operation_ids(records: dict[str, StoredSchemaChangeRecord], schema_change_id: str) -> dict[int, str]:
    """Return the ID of each operation of a schema change, by its position."""
    return {
        _integer(records[operation_id].properties["position"]): operation_id
        for operation_id in records[schema_change_id].peers(HAS_OPERATION)
    }


def child_ids(records: dict[str, StoredSchemaChangeRecord], parent_id: str, edge_type: str) -> list[str]:
    """Return the records at the end of the edges of one type that leave a record, in the order of their position."""
    return sorted(
        records[parent_id].peers(edge_type), key=lambda record_id: _integer(records[record_id].properties["position"])
    )


def statuses(records: dict[str, StoredSchemaChangeRecord], record_ids: Sequence[str]) -> list[object]:
    return [records[record_id].properties["status"] for record_id in record_ids]


def _integer(value: object) -> int:
    assert isinstance(value, int)
    return value


def main_branch() -> Branch:
    return Branch(name=MAIN, is_default=True)


@dataclass(frozen=True)
class MergeScenario:
    """A merge of `branch-1` with four steps, whose second step leaves out one operation of three."""

    main_before: StoredChange
    main_after: StoredChange
    model_change: StoredChange
    seats_change: StoredChange
    label_change: StoredChange
    created: CreatedMergeApplication

    @property
    def default_step_id(self) -> str:
        return self.created.step_ids[0]

    @property
    def model_step_id(self) -> str:
        return self.created.step_ids[1]

    @property
    def skipped_step_id(self) -> str:
        return self.created.step_ids[2]

    @property
    def label_step_id(self) -> str:
        return self.created.step_ids[3]

    @property
    def copies(self) -> list[SchemaChangeCopy]:
        """The copies of the two applied steps of the branch, the first one named as the default branch names `model`."""
        return [
            SchemaChangeCopy(
                step_id=self.model_step_id,
                version=3,
                operations=(
                    set_model_property(element_name="hw_model", property_name="label", value="Model"),
                    set_model_property(
                        element_name="hw_model", property_name="description", value="The model of the car"
                    ),
                ),
                operation_positions=(0, 2),
            ),
            SchemaChangeCopy(
                step_id=self.label_step_id, version=4, operations=(SET_CAR_LABEL,), operation_positions=(0,)
            ),
        ]


@dataclass(frozen=True)
class MergeChanges:
    """The schema changes of both branches that a merge of `branch-1` reads."""

    main_before: StoredChange
    main_after: StoredChange
    model_change: StoredChange
    seats_change: StoredChange
    label_change: StoredChange


async def store_merge_changes(db: InfrahubDatabase) -> MergeChanges:
    """Store two schema changes of the default branch and three of `branch-1`, the first of which names `model`."""
    main_before = await store_change(db=db, branch=MAIN, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    main_after = await store_change(
        db=db,
        branch=MAIN,
        operations=[set_model_property(element_name="model", property_name="name", value="hw_model")],
        version=2,
        parent_id=main_before.id,
    )
    model_change = await store_change(
        db=db, branch=BRANCH, operations=MODEL_OPERATIONS, version=2, parent_id=main_before.id
    )
    seats_change = await store_change(
        db=db, branch=BRANCH, operations=[REMOVE_NBR_SEATS], version=3, parent_id=model_change.id
    )
    label_change = await store_change(
        db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=4, parent_id=seats_change.id
    )
    return MergeChanges(
        main_before=main_before,
        main_after=main_after,
        model_change=model_change,
        seats_change=seats_change,
        label_change=label_change,
    )


async def create_four_step_merge(db: InfrahubDatabase, changes: MergeChanges) -> MergeScenario:
    """Store the application of a merge of these schema changes, with its steps not started."""
    created = await build_merge_application_repository(db=db).create_merge_application(
        target_branch=MAIN,
        source_branch=BRANCH,
        branched_from=BRANCHED_FROM,
        at=MERGE_AT,
        steps=[
            whole_step(change=changes.main_after, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
            planned_step(
                change=changes.model_change,
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                applied=[
                    (0, set_model_property(element_name="hw_model", property_name="label", value="Model")),
                    (
                        2,
                        set_model_property(
                            element_name="hw_model", property_name="description", value="The model of the car"
                        ),
                    ),
                ],
                left_out=[
                    LeftOutOperation(
                        position=1,
                        operation=REMOVE_COLOR,
                        reason=SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
                    )
                ],
            ),
            planned_step(
                change=changes.seats_change,
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                applied=[],
                left_out=[
                    LeftOutOperation(
                        position=0,
                        operation=REMOVE_NBR_SEATS,
                        reason=SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
                    )
                ],
            ),
            whole_step(change=changes.label_change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
        ],
        user_id=USER_ID,
    )
    return MergeScenario(
        main_before=changes.main_before,
        main_after=changes.main_after,
        model_change=changes.model_change,
        seats_change=changes.seats_change,
        label_change=changes.label_change,
        created=created,
    )


async def create_merge_scenario(db: InfrahubDatabase) -> MergeScenario:
    """Store the schema changes of both branches and the application of the merge, with its steps not started."""
    return await create_four_step_merge(db=db, changes=await store_merge_changes(db=db))


async def run_step(db: InfrahubDatabase, scenario: MergeScenario, step_id: str, at: Timestamp) -> None:
    """Mark a step running at `at`, then applied.

    While it runs, the step of the model change stores two applied migration records: the first is caused by the
    first stored operation of the model change, and the second by its first and its third.
    """
    merges = build_merge_application_repository(db=db)
    assert await merges.mark_step_running(step_id=step_id, at=at) is True
    if step_id == scenario.model_step_id:
        records = build_schema_change_repository(db=db)
        await records.create_migration_records(
            step_id=step_id,
            migrations=[
                attribute_migration(field_name="hw_model", causes=[stated_cause(position=0)]),
                attribute_migration(
                    field_name="hw_model", causes=[stated_cause(position=0), derived_cause(position=2)]
                ),
            ],
        )
        await records.set_migration_records_status(
            step_id=step_id,
            positions=[0, 1],
            status=SchemaChangeMigrationStatus.APPLIED,
            nbr_migrations_executed=2,
            errors=[],
        )
    assert await merges.mark_step_applied(step_id=step_id) is True


async def run_first_two_steps(db: InfrahubDatabase, scenario: MergeScenario) -> list[str]:
    """Run the step of the default branch and the step that leaves an operation out, and return the migration records of the second one.

    The load of the model change has one migration record of its own, caused by its first operation.
    """
    await build_schema_change_repository(db=db).create_migration_records(
        step_id=scenario.model_change.load_step_id,
        migrations=[attribute_migration(field_name="model", causes=[stated_cause(position=0)])],
    )
    await run_step(db=db, scenario=scenario, step_id=scenario.default_step_id, at=FIRST_STEP_AT)
    await run_step(db=db, scenario=scenario, step_id=scenario.model_step_id, at=SECOND_STEP_AT)
    return child_ids(await read_schema_change_records(db=db), scenario.model_step_id, HAS_MIGRATION)


async def run_steps(db: InfrahubDatabase, scenario: MergeScenario) -> list[str]:
    """Run the three steps that apply an operation, and return the migration records of the step that leaves one out."""
    migration_ids = await run_first_two_steps(db=db, scenario=scenario)
    await run_step(db=db, scenario=scenario, step_id=scenario.label_step_id, at=THIRD_STEP_AT)
    return migration_ids


SERIAL_OPTIONAL_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="model", property_name="optional"
)
CAR_UNIQUENESS_PATH = SchemaPath(
    path_type=SchemaPathType.NODE,
    schema_kind="TestCar",
    field_name="uniqueness_constraints",
    property_name="uniqueness_constraints",
)
MODEL_UNIQUE_PATH = SchemaPath(
    path_type=SchemaPathType.ATTRIBUTE,
    schema_kind="TestCar",
    schema_id="17f3a0c1-0000-4a6b-9c3d-2e4f6a8b0c1d",
    field_name="model",
    property_name="unique",
)


def validation_outcomes() -> list[ValidationOutcome]:
    """Return a failed, a passed and an errored outcome; the first two hold causes at stored positions 0 and 2."""
    return [
        ValidationOutcome(
            constraint_name="attribute.optional.update",
            schema_path=SERIAL_OPTIONAL_PATH,
            result=SchemaChangeValidationResult.FAILED,
            error=None,
            failing_nodes_total=12,
            failing_node_ids=(ATLANTA_ID, BOSTON_ID),
            failing_node_details=("model='Volt'", ""),
            causes=(stated_cause(position=0),),
        ),
        ValidationOutcome(
            constraint_name="attribute.unique.update",
            schema_path=MODEL_UNIQUE_PATH,
            result=SchemaChangeValidationResult.PASSED,
            error=None,
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(stated_cause(position=0), derived_cause(position=2)),
        ),
        ValidationOutcome(
            constraint_name="node.uniqueness_constraints.update",
            schema_path=CAR_UNIQUENESS_PATH,
            result=SchemaChangeValidationResult.ERROR,
            error="The checker could not read the nodes",
            failing_nodes_total=0,
            failing_node_ids=(),
            failing_node_details=(),
            causes=(),
        ),
    ]


EXPECTED_VALIDATION_PROPERTIES = [
    {
        "position": 0,
        "constraint_name": "attribute.optional.update",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "field_name": "model",
        "property_name": "optional",
        "result": "failed",
        "failing_nodes_total": 12,
        "failing_node_ids": [ATLANTA_ID, BOSTON_ID],
        "failing_node_details": ["model='Volt'", ""],
    },
    {
        "position": 1,
        "constraint_name": "attribute.unique.update",
        "path_type": "attribute",
        "schema_kind": "TestCar",
        "field_name": "model",
        "property_name": "unique",
        "result": "passed",
        "failing_nodes_total": 0,
        "failing_node_ids": [],
        "failing_node_details": [],
    },
    {
        "position": 2,
        "constraint_name": "node.uniqueness_constraints.update",
        "path_type": "node",
        "schema_kind": "TestCar",
        "field_name": "uniqueness_constraints",
        "property_name": "uniqueness_constraints",
        "result": "error",
        "error": "The checker could not read the nodes",
        "failing_nodes_total": 0,
        "failing_node_ids": [],
        "failing_node_details": [],
    },
]


def validation_properties(
    records: dict[str, StoredSchemaChangeRecord], validation_ids: Sequence[str]
) -> list[dict[str, object]]:
    return [
        {key: value for key, value in records[record_id].properties.items() if key not in {"uuid", "created_at"}}
        for record_id in validation_ids
    ]


async def test_refused_merge_without_steps_is_stored_until_the_next_merge(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_merge_application_repository(db=db)
    created = await repository.create_merge_application(
        target_branch=MAIN,
        source_branch=BRANCH,
        branched_from=BRANCHED_FROM,
        at=MERGE_AT,
        steps=(),
        user_id=USER_ID,
    )
    assert created.step_ids == ()
    running = await repository.get_merge_application(branch=BRANCH, merge_at=MERGE_AT)
    assert running is not None
    assert running.application.uuid == created.application_id
    assert running.application.status == SchemaChangeApplicationStatus.RUNNING
    assert running.steps == ()

    error = "Cannot merge because data constraints failed."
    assert await repository.close_merge_application(
        application_id=created.application_id,
        status=SchemaChangeApplicationStatus.REFUSED,
        error=error,
        user_id=USER_ID,
    )
    refused = await repository.get_latest_merge_application(branch=BRANCH)
    assert refused is not None
    assert refused.application.uuid == created.application_id
    assert refused.application.status == SchemaChangeApplicationStatus.REFUSED
    assert refused.application.error == error
    assert refused.steps == ()

    assert await repository.delete_unapplied_merge_applications(branch=BRANCH, batch_size=2) == 1
    assert await repository.get_merge_application(branch=BRANCH, merge_at=MERGE_AT) is None


class TestMergeApplicationOfFourSteps:
    """The writes and the refusals on one merge application whose steps have not started.

    The tests run in the order written: the tests that store nothing come first, then those that add records or
    change a step, each of which compares the records with those it read before its call.
    """

    @pytest.fixture(scope="class")
    async def scenario(self, db: InfrahubDatabase, empty_database_scope_class: None) -> MergeScenario:
        return await create_merge_scenario(db=db)

    async def test_create_merge_application_stores_a_running_application_and_one_step_for_each_schema_change(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        records = await read_schema_change_records(db=db)
        application = records[scenario.created.application_id]
        assert application.label == "SchemaChangeApplication"
        assert {
            key: value
            for key, value in application.properties.items()
            if key not in {"uuid", "created_at", "updated_at"}
        } == {
            "target_branch": "main",
            "application_type": "merge",
            "source_branch": "branch-1",
            "status": "running",
            "at": "2026-12-07T10:00:00.000000Z",
            "created_by": USER_ID,
            "updated_by": USER_ID,
        }
        assert application.properties["created_at"] == application.properties["updated_at"]
        assert child_ids(records, scenario.created.application_id, APPLICATION_HAS_STEP) == list(
            scenario.created.step_ids
        )
        assert [
            {
                key: value
                for key, value in records[step_id].properties.items()
                if key not in {"uuid", "created_at", "updated_at"}
            }
            for step_id in scenario.created.step_ids
        ] == [
            {
                "position": 0,
                "direction": "default_on_branch",
                "status": "waiting",
                "summary": "testcar_model_update",
                "source_schema_change_id": scenario.main_after.id,
                "left_out_operations": "[]",
            },
            {
                "position": 1,
                "direction": "branch_on_default",
                "status": "waiting",
                "summary": "testcar_model_update_and_2_more",
                "source_schema_change_id": scenario.model_change.id,
                "left_out_operations": (
                    '[{"position": 1, "operation": {"operation_type": "element_remove", "kind": "TestCar", '
                    '"section": "attributes", "element_name": "color"}, "reason": "already_removed_on_default_branch"}]'
                ),
            },
            {
                "position": 2,
                "direction": "branch_on_default",
                "status": "skipped",
                "summary": "testcar_nbr_seats_remove",
                "source_schema_change_id": scenario.seats_change.id,
                "left_out_operations": (
                    '[{"position": 0, "operation": {"operation_type": "element_remove", "kind": "TestCar", '
                    '"section": "attributes", "element_name": "nbr_seats"}, "reason": "already_removed_on_default_branch"}]'
                ),
            },
            {
                "position": 3,
                "direction": "branch_on_default",
                "status": "waiting",
                "summary": "testcar_label_update",
                "source_schema_change_id": scenario.label_change.id,
                "left_out_operations": "[]",
            },
        ]
        assert {
            change.id: sorted(records[change.id].peers(HAS_STEP))
            for change in (
                scenario.main_before,
                scenario.main_after,
                scenario.model_change,
                scenario.seats_change,
                scenario.label_change,
            )
        } == {
            scenario.main_before.id: [scenario.main_before.load_step_id],
            scenario.main_after.id: sorted([scenario.main_after.load_step_id, scenario.default_step_id]),
            scenario.model_change.id: sorted([scenario.model_change.load_step_id, scenario.model_step_id]),
            scenario.seats_change.id: sorted([scenario.seats_change.load_step_id, scenario.skipped_step_id]),
            scenario.label_change.id: sorted([scenario.label_change.load_step_id, scenario.label_step_id]),
        }

    async def test_create_merge_application_with_a_schema_change_that_is_not_stored_raises_and_stores_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        missing = StoredChange(
            stored=StoredSchemaChange(
                schema_change_id=MISSING_ID,
                version=5,
                applied_at=FIRST_STEP_AT,
                summary="testcar_label_update",
                source=SchemaChangeSource.USER,
                operations=(SET_CAR_LABEL,),
            ),
            load_step_id=MISSING_ID,
        )
        before = await read_schema_change_records(db=db)

        with pytest.raises(QueryError, match=QUERY_ERROR):
            await build_merge_application_repository(db=db).create_merge_application(
                target_branch=MAIN,
                source_branch=BRANCH,
                branched_from=BRANCHED_FROM,
                at=MERGE_AT,
                steps=[
                    whole_step(change=scenario.label_change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                    whole_step(change=missing, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                ],
                user_id=USER_ID,
            )

        assert await read_schema_change_records(db=db) == before

    async def test_marking_a_step_that_is_not_stored_returns_false_and_changes_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        repository = build_merge_application_repository(db=db)
        before = await read_schema_change_records(db=db)

        assert await repository.mark_step_running(step_id=MISSING_ID, at=FIRST_STEP_AT) is False
        assert await repository.mark_step_applied(step_id=MISSING_ID) is False
        assert await read_schema_change_records(db=db) == before

    async def test_create_final_validation_records_of_an_application_that_is_not_stored_raises_and_stores_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        with pytest.raises(QueryError, match=QUERY_ERROR):
            await build_merge_application_repository(db=db).create_final_validation_records(
                application_id=MISSING_ID, validations=validation_outcomes()
            )

        assert await read_schema_change_records(db=db) == before

    async def test_complete_merge_application_that_is_not_stored_returns_false_and_stores_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        completed = await build_merge_application_repository(db=db).complete_merge_application(
            application_id=MISSING_ID,
            default_branch=MAIN,
            copies=scenario.copies,
            parent_id=scenario.main_after.id,
            user_id=USER_ID,
        )

        assert completed is False
        assert await read_schema_change_records(db=db) == before

    async def test_close_merge_application_that_is_not_stored_returns_false_and_changes_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        closed = await build_merge_application_repository(db=db).close_merge_application(
            application_id=MISSING_ID,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            error=FAILURE,
            user_id=SYSTEM_USER_ID,
        )

        assert closed is False
        assert await read_schema_change_records(db=db) == before

    async def test_undo_merge_completion_of_an_application_that_is_not_stored_returns_false_and_changes_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        assert await build_merge_application_repository(db=db).undo_merge_completion(application_id=MISSING_ID) is False
        assert await read_schema_change_records(db=db) == before

    async def test_create_final_validation_records_stores_each_outcome_under_the_application_with_no_link(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        await build_merge_application_repository(db=db).create_final_validation_records(
            application_id=scenario.created.application_id, validations=validation_outcomes()
        )

        records = await read_schema_change_records(db=db)
        validation_ids = child_ids(records, scenario.created.application_id, APPLICATION_HAS_VALIDATION)
        assert set(records) - set(before) == set(validation_ids)
        assert validation_properties(records, validation_ids) == EXPECTED_VALIDATION_PROPERTIES
        assert [
            (record_id, edge_type)
            for record_id, record in records.items()
            for edge_type, peer_id, _ in record.edges
            if peer_id in validation_ids
        ] == [(scenario.created.application_id, APPLICATION_HAS_VALIDATION)] * 3

    async def test_create_step_validation_records_links_each_outcome_to_the_operations_of_its_step(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)
        failed, passed, errored = validation_outcomes()

        await build_merge_application_repository(db=db).create_step_validation_records(
            validations={
                scenario.default_step_id: [],
                scenario.model_step_id: [failed, passed, errored],
                scenario.label_step_id: [failed],
            }
        )

        records = await read_schema_change_records(db=db)
        model_ids = child_ids(records, scenario.model_step_id, HAS_VALIDATION)
        label_ids = child_ids(records, scenario.label_step_id, HAS_VALIDATION)
        assert set(records) - set(before) == {*model_ids, *label_ids}
        assert validation_properties(records, model_ids) == EXPECTED_VALIDATION_PROPERTIES
        assert validation_properties(records, label_ids) == EXPECTED_VALIDATION_PROPERTIES[:1]
        model_operations = operation_ids(records, scenario.model_change.id)
        label_operations = operation_ids(records, scenario.label_change.id)
        assert {
            operation_id: sorted(record.causes(CAUSED_VALIDATION))
            for operation_id, record in records.items()
            if record.causes(CAUSED_VALIDATION)
        } == {
            model_operations[0]: sorted([(model_ids[0], "stated"), (model_ids[1], "stated")]),
            model_operations[2]: [(model_ids[1], "derived")],
            label_operations[0]: [(label_ids[0], "stated")],
        }

    async def test_create_step_validation_records_of_a_step_that_is_not_stored_raises_and_changes_nothing(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        before = await read_schema_change_records(db=db)

        with pytest.raises(QueryError, match=QUERY_ERROR):
            await build_merge_application_repository(db=db).create_step_validation_records(
                validations={MISSING_ID: validation_outcomes()}
            )

        assert await read_schema_change_records(db=db) == before

    async def test_mark_step_running_stores_the_timestamp_and_mark_step_applied_keeps_it(
        self, db: InfrahubDatabase, scenario: MergeScenario
    ) -> None:
        repository = build_merge_application_repository(db=db)
        before = await read_schema_change_records(db=db)

        running = await repository.mark_step_running(step_id=scenario.model_step_id, at=SECOND_STEP_AT)

        after_running = await read_schema_change_records(db=db)
        assert running is True
        assert {record_id for record_id, record in after_running.items() if record != before[record_id]} == {
            scenario.model_step_id
        }
        step_before = before[scenario.model_step_id].properties
        step_running = after_running[scenario.model_step_id].properties
        assert {key for key, value in step_running.items() if step_before.get(key) != value} == {
            "status",
            "at",
            "updated_at",
        }
        assert (step_running["status"], step_running["at"]) == ("running", "2026-12-07T10:00:02.000000Z")

        applied = await repository.mark_step_applied(step_id=scenario.model_step_id)

        after_applied = await read_schema_change_records(db=db)
        assert applied is True
        assert after_applied[scenario.model_step_id].properties["status"] == "applied"
        assert after_applied[scenario.model_step_id].properties["at"] == "2026-12-07T10:00:02.000000Z"
        assert {record_id for record_id, record in after_applied.items() if record != after_running[record_id]} == {
            scenario.model_step_id
        }


@dataclass(frozen=True)
class RefusedCopyCase:
    name: str
    step_index: int
    """The index, among the steps of the merge, of the step that the copy names."""


REFUSED_COPY_CASES: list[RefusedCopyCase] = [
    RefusedCopyCase(name="step_that_applies_a_schema_change_of_the_default_branch", step_index=0),
    RefusedCopyCase(name="skipped_step", step_index=2),
    RefusedCopyCase(name="step_that_did_not_start", step_index=3),
]


@dataclass(frozen=True)
class RunMerge:
    scenario: MergeScenario
    migration_ids: list[str]
    """The migration records of the step that leaves an operation out."""


class TestCompletionOfAMerge:
    """The completion of a merge whose step of the default branch and step that leaves an operation out are applied.

    The tests run in the order written: the refusals run while the last step has not started, then the completion
    runs that step and completes the merge.
    """

    @pytest.fixture(scope="class")
    async def run_merge(self, db: InfrahubDatabase, empty_database_scope_class: None) -> RunMerge:
        scenario = await create_merge_scenario(db=db)
        return RunMerge(scenario=scenario, migration_ids=await run_first_two_steps(db=db, scenario=scenario))

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_COPY_CASES])
    async def test_complete_merge_application_refuses_a_copy_of_a_step_that_did_not_apply_a_schema_change_of_the_branch(
        self, db: InfrahubDatabase, run_merge: RunMerge, case: RefusedCopyCase
    ) -> None:
        scenario = run_merge.scenario
        before = await read_schema_change_records(db=db)
        step_id = scenario.created.step_ids[case.step_index]

        with pytest.raises(
            ValueError,
            match=(
                rf"^The step {step_id} of a copy is not an applied step of the application "
                rf"{scenario.created.application_id} that applied a schema change of the merged branch$"
            ),
        ):
            await build_merge_application_repository(db=db).complete_merge_application(
                application_id=scenario.created.application_id,
                default_branch=MAIN,
                copies=[
                    scenario.copies[0],
                    SchemaChangeCopy(step_id=step_id, version=4, operations=(SET_CAR_LABEL,), operation_positions=(0,)),
                ],
                parent_id=scenario.main_after.id,
                user_id=USER_ID,
            )

        assert await read_schema_change_records(db=db) == before

    async def test_complete_merge_application_copies_each_applied_step_of_the_branch_to_the_default_branch(
        self, db: InfrahubDatabase, run_merge: RunMerge
    ) -> None:
        scenario = run_merge.scenario
        migration_ids = run_merge.migration_ids
        await run_step(db=db, scenario=scenario, step_id=scenario.label_step_id, at=THIRD_STEP_AT)
        before = await read_schema_change_records(db=db)
        load_migration_ids = before[scenario.model_change.load_step_id].peers(HAS_MIGRATION)

        completed = await build_merge_application_repository(db=db).complete_merge_application(
            application_id=scenario.created.application_id,
            default_branch=MAIN,
            copies=scenario.copies,
            parent_id=scenario.main_after.id,
            user_id=USER_ID,
        )

        assert completed is True
        records = await read_schema_change_records(db=db)
        copy_ids = sorted(
            (
                record_id
                for record_id, record in records.items()
                if record.label == "SchemaChange" and record_id not in before
            ),
            key=lambda record_id: _integer(records[record_id].properties["version"]),
        )
        assert [
            {key: value for key, value in records[copy_id].properties.items() if key not in {"uuid", "updated_at"}}
            for copy_id in copy_ids
        ] == [
            {
                "branch": "main",
                "status": "applied",
                "source": "user",
                "version": 3,
                "summary": "testcar_hw_model_update_and_1_more",
                "format_version": 1,
                "applied_at": "2026-12-07T10:00:02.000000Z",
                "created_at": "2026-12-07T10:00:02.000000Z",
                "created_by": USER_ID,
                "updated_by": USER_ID,
            },
            {
                "branch": "main",
                "status": "applied",
                "source": "user",
                "version": 4,
                "summary": "testcar_label_update",
                "format_version": 1,
                "applied_at": "2026-12-07T10:00:03.000000Z",
                "created_at": "2026-12-07T10:00:03.000000Z",
                "created_by": USER_ID,
                "updated_by": USER_ID,
            },
        ]
        model_copy_id, label_copy_id = copy_ids
        assert records[model_copy_id].peers(HAS_PARENT) == [scenario.main_after.id]
        assert records[label_copy_id].peers(HAS_PARENT) == [model_copy_id]

        reader = build_schema_change_history_reader(db=db)
        pages = await reader.list_operations(schema_change_ids=copy_ids, limit=10, offset=0)
        assert {
            copy_id: [(stored.position, stored.operation) for stored in pages[copy_id].operations]
            for copy_id in copy_ids
        } == {
            model_copy_id: [
                (0, set_model_property(element_name="hw_model", property_name="label", value="Model")),
                (
                    1,
                    set_model_property(
                        element_name="hw_model", property_name="description", value="The model of the car"
                    ),
                ),
            ],
            label_copy_id: [(0, SET_CAR_LABEL)],
        }
        copy_operations = operation_ids(records, model_copy_id)
        assert {
            records[operation_id].properties["created_at"]
            for copy_id in copy_ids
            for operation_id in records[copy_id].peers(HAS_OPERATION)
        } == {"2026-12-07T10:00:02.000000Z", "2026-12-07T10:00:03.000000Z"}

        assert {
            schema_change_id: sorted(records[schema_change_id].peers(HAS_STEP))
            for schema_change_id in (
                scenario.main_after.id,
                scenario.model_change.id,
                scenario.seats_change.id,
                scenario.label_change.id,
                model_copy_id,
                label_copy_id,
            )
        } == {
            scenario.main_after.id: sorted([scenario.main_after.load_step_id, scenario.default_step_id]),
            scenario.model_change.id: [scenario.model_change.load_step_id],
            scenario.seats_change.id: sorted([scenario.seats_change.load_step_id, scenario.skipped_step_id]),
            scenario.label_change.id: [scenario.label_change.load_step_id],
            model_copy_id: [scenario.model_step_id],
            label_copy_id: [scenario.label_step_id],
        }

        branch_operations = operation_ids(records, scenario.model_change.id)
        assert {
            position: records[operation_id].causes(CAUSED_MIGRATION)
            for position, operation_id in copy_operations.items()
        } == {
            0: sorted([(migration_ids[0], "stated"), (migration_ids[1], "stated")]),
            1: [(migration_ids[1], "derived")],
        }
        assert {
            position: records[operation_id].causes(CAUSED_MIGRATION)
            for position, operation_id in branch_operations.items()
        } == {0: [(load_migration_ids[0], "stated")], 1: [], 2: []}

        assert records[scenario.created.application_id].properties["status"] == "applied"
        assert statuses(records, scenario.created.step_ids) == ["applied", "applied", "skipped", "applied"]
        assert {
            step_id: (records[step_id].properties["source_schema_change_id"], records[step_id].properties["summary"])
            for step_id in (scenario.model_step_id, scenario.label_step_id)
        } == {
            scenario.model_step_id: (scenario.model_change.id, "testcar_model_update_and_2_more"),
            scenario.label_step_id: (scenario.label_change.id, "testcar_label_update"),
        }
        assert set(records) - set(before) == {
            *copy_ids,
            *(operation_id for copy_id in copy_ids for operation_id in records[copy_id].peers(HAS_OPERATION)),
        }
        assert set(before) - set(records) == set()


async def test_complete_merge_application_copies_no_staged_schema_change_and_numbers_the_copies_after_the_applied_ones(
    db: InfrahubDatabase, empty_database: None
) -> None:
    history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=MAIN,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED, SchemaChangeStatus.RUNNING],
            ),
            BranchHistorySeed(branch=BRANCH, changes=[SchemaChangeStatus.RUNNING], first_version=2),
        ],
    )
    staged_on_main = history.on_branch(MAIN)[2]
    staged_on_branch = history.on_branch(BRANCH)[0]
    for staged in (staged_on_main, staged_on_branch):
        await set_schema_change_status(db=db, schema_change_id=staged.id, status="staged")
    applied_on_branch = await store_change(
        db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=2, parent_id=history.on_branch(MAIN)[0].id
    )
    repository = build_merge_application_repository(db=db)
    created = await repository.create_merge_application(
        target_branch=MAIN,
        source_branch=BRANCH,
        branched_from=BRANCHED_FROM,
        at=MERGE_AT,
        steps=[whole_step(change=applied_on_branch, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT)],
        user_id=USER_ID,
    )
    await repository.mark_step_running(step_id=created.step_ids[0], at=FIRST_STEP_AT)
    await repository.mark_step_applied(step_id=created.step_ids[0])
    next_version = await build_schema_change_version_resolver(db=db, default_branch_name=MAIN).resolve_next(
        branch=main_branch()
    )
    before = await read_schema_change_records(db=db)

    completed = await repository.complete_merge_application(
        application_id=created.application_id,
        default_branch=MAIN,
        copies=[
            SchemaChangeCopy(
                step_id=created.step_ids[0],
                version=next_version.version,
                operations=(SET_CAR_LABEL,),
                operation_positions=(0,),
            )
        ],
        parent_id=next_version.parent_id,
        user_id=USER_ID,
    )

    assert completed is True
    records = await read_schema_change_records(db=db)
    copy_ids = [
        record_id for record_id, record in records.items() if record.label == "SchemaChange" and record_id not in before
    ]
    assert len(copy_ids) == 1
    assert records[copy_ids[0]].properties["version"] == 3
    assert records[copy_ids[0]].properties["branch"] == "main"
    assert records[copy_ids[0]].peers(HAS_PARENT) == [history.on_branch(MAIN)[1].id]
    assert sorted(
        (str(record.properties["branch"]), str(record.properties["status"]), str(record.properties.get("version")))
        for record in records.values()
        if record.label == "SchemaChange"
    ) == [
        ("branch-1", "applied", "2"),
        ("branch-1", "staged", "None"),
        ("main", "applied", "1"),
        ("main", "applied", "2"),
        ("main", "applied", "3"),
        ("main", "staged", "None"),
    ]
    assert {staged.id: records[staged.id] for staged in (staged_on_main, staged_on_branch)} == {
        staged.id: before[staged.id] for staged in (staged_on_main, staged_on_branch)
    }


@dataclass(frozen=True)
class CloseCase:
    name: str
    status: SchemaChangeApplicationStatus
    started: bool
    """Whether the first step was applied and the second one was running when the merge stopped."""

    error: str
    expected_step_statuses: list[str]
    expected_step_errors: list[str | None]
    expected_migration_statuses: list[list[str]]
    """The status of each migration record of the first and of the second step, in the order of their position."""

    expected_migration_errors: list[list[list[str]]]
    """The errors of each migration record of the first and of the second step, in the order of their position."""


CLOSE_CASES: list[CloseCase] = [
    CloseCase(
        name="refused_before_any_step_started",
        status=SchemaChangeApplicationStatus.REFUSED,
        started=False,
        error=REFUSAL,
        expected_step_statuses=["not_reached", "not_reached", "skipped", "not_reached"],
        expected_step_errors=[None, None, None, None],
        expected_migration_statuses=[[], []],
        expected_migration_errors=[[], []],
    ),
    CloseCase(
        name="rolled_back_after_the_second_step_failed",
        status=SchemaChangeApplicationStatus.ROLLED_BACK,
        started=True,
        error=FAILURE,
        expected_step_statuses=["rolled_back", "failed", "skipped", "not_reached"],
        expected_step_errors=[None, FAILURE, None, None],
        expected_migration_statuses=[["rolled_back"], ["rolled_back", "failed", "cancelled", "failed"]],
        expected_migration_errors=[[[]], [[], [FAILURE], [], [MIGRATION_ERROR]]],
    ),
    CloseCase(
        name="failed_when_the_rollback_did_not_complete",
        status=SchemaChangeApplicationStatus.FAILED,
        started=True,
        error=FAILURE,
        expected_step_statuses=["applied", "failed", "skipped", "not_reached"],
        expected_step_errors=[None, FAILURE, None, None],
        expected_migration_statuses=[["applied"], ["applied", "failed", "cancelled", "failed"]],
        expected_migration_errors=[[[]], [[], [FAILURE], [], [MIGRATION_ERROR]]],
    ),
]


async def start_steps(db: InfrahubDatabase, scenario: MergeScenario) -> None:
    """Apply the first step with one migration record, and leave the second one running with four records.

    The records of the second step are applied, running, waiting and failed, in the order of their position.
    """
    records = build_schema_change_repository(db=db)
    merges = build_merge_application_repository(db=db)
    await merges.mark_step_running(step_id=scenario.default_step_id, at=FIRST_STEP_AT)
    await records.create_migration_records(step_id=scenario.default_step_id, migrations=[attribute_migration()])
    await records.set_migration_records_status(
        step_id=scenario.default_step_id,
        positions=[0],
        status=SchemaChangeMigrationStatus.APPLIED,
        nbr_migrations_executed=1,
        errors=[],
    )
    await merges.mark_step_applied(step_id=scenario.default_step_id)
    await merges.mark_step_running(step_id=scenario.model_step_id, at=SECOND_STEP_AT)
    await records.create_migration_records(step_id=scenario.model_step_id, migrations=[attribute_migration()] * 4)
    for position, status, errors in (
        (0, SchemaChangeMigrationStatus.APPLIED, []),
        (1, SchemaChangeMigrationStatus.RUNNING, []),
        (3, SchemaChangeMigrationStatus.FAILED, [MIGRATION_ERROR]),
    ):
        await records.set_migration_records_status(
            step_id=scenario.model_step_id,
            positions=[position],
            status=status,
            nbr_migrations_executed=None,
            errors=errors,
        )


@dataclass(frozen=True)
class MergesToClose:
    by_case: dict[str, MergeScenario]
    """The merge that each case of `CLOSE_CASES` closes, by the name of the case."""

    failed_then_rolled_back: MergeScenario
    """A merge whose first step is applied and whose second one is running, which a test closes twice."""


class TestClosingOfAMerge:
    """Each test closes a merge application of its own; all of them read the same stored schema changes."""

    @pytest.fixture(scope="class")
    async def merges_to_close(self, db: InfrahubDatabase, empty_database_scope_class: None) -> MergesToClose:
        changes = await store_merge_changes(db=db)
        by_case: dict[str, MergeScenario] = {}
        for case in CLOSE_CASES:
            by_case[case.name] = await create_four_step_merge(db=db, changes=changes)
            if case.started:
                await start_steps(db=db, scenario=by_case[case.name])
        failed_then_rolled_back = await create_four_step_merge(db=db, changes=changes)
        await start_steps(db=db, scenario=failed_then_rolled_back)
        return MergesToClose(by_case=by_case, failed_then_rolled_back=failed_then_rolled_back)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CLOSE_CASES])
    async def test_close_merge_application_stores_the_status_and_the_error_and_closes_the_steps_and_their_migration_records(
        self, db: InfrahubDatabase, merges_to_close: MergesToClose, case: CloseCase
    ) -> None:
        scenario = merges_to_close.by_case[case.name]

        closed = await build_merge_application_repository(db=db).close_merge_application(
            application_id=scenario.created.application_id, status=case.status, error=case.error, user_id=SYSTEM_USER_ID
        )

        assert closed is True
        records = await read_schema_change_records(db=db)
        application = records[scenario.created.application_id]
        assert (
            application.properties["status"],
            application.properties["error"],
            application.properties["updated_by"],
        ) == (
            case.status.value,
            case.error,
            SYSTEM_USER_ID,
        )
        assert statuses(records, scenario.created.step_ids) == case.expected_step_statuses
        assert [
            records[step_id].properties.get("error") for step_id in scenario.created.step_ids
        ] == case.expected_step_errors
        migration_ids = [
            child_ids(records, step_id, HAS_MIGRATION) for step_id in (scenario.default_step_id, scenario.model_step_id)
        ]
        assert [statuses(records, step_migration_ids) for step_migration_ids in migration_ids] == (
            case.expected_migration_statuses
        )
        assert [
            [records[migration_id].properties["errors"] for migration_id in step_migration_ids]
            for step_migration_ids in migration_ids
        ] == case.expected_migration_errors

    async def test_close_merge_application_as_rolled_back_after_failed_rolls_back_what_was_applied(
        self, db: InfrahubDatabase, merges_to_close: MergesToClose
    ) -> None:
        scenario = merges_to_close.failed_then_rolled_back
        repository = build_merge_application_repository(db=db)
        await repository.close_merge_application(
            application_id=scenario.created.application_id,
            status=SchemaChangeApplicationStatus.FAILED,
            error=FAILURE,
            user_id=SYSTEM_USER_ID,
        )

        closed = await repository.close_merge_application(
            application_id=scenario.created.application_id,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            error=FAILURE,
            user_id=SYSTEM_USER_ID,
        )

        assert closed is True
        records = await read_schema_change_records(db=db)
        assert records[scenario.created.application_id].properties["status"] == "rolled_back"
        assert statuses(records, scenario.created.step_ids) == ["rolled_back", "failed", "skipped", "not_reached"]
        assert [
            statuses(records, child_ids(records, step_id, HAS_MIGRATION))
            for step_id in (scenario.default_step_id, scenario.model_step_id)
        ] == [["rolled_back"], ["rolled_back", "failed", "cancelled", "failed"]]
        assert [
            records[migration_id].properties["errors"]
            for migration_id in child_ids(records, scenario.model_step_id, HAS_MIGRATION)
        ] == [[], [FAILURE], [], [MIGRATION_ERROR]]


def without_application_status(
    records: dict[str, StoredSchemaChangeRecord], application_id: str
) -> dict[str, tuple[str, dict[str, object], tuple[tuple[str, str, str], ...]]]:
    """Return every record with its properties and edges, without what the completion writes on the application."""
    written = {"status", "updated_at", "updated_by"}
    return {
        record_id: (
            record.label,
            {
                key: value
                for key, value in record.properties.items()
                if record_id != application_id or key not in written
            },
            record.edges,
        )
        for record_id, record in records.items()
    }


async def test_complete_merge_application_that_was_rolled_back_returns_false_and_changes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    scenario = await create_merge_scenario(db=db)
    await run_steps(db=db, scenario=scenario)
    repository = build_merge_application_repository(db=db)
    await repository.close_merge_application(
        application_id=scenario.created.application_id,
        status=SchemaChangeApplicationStatus.ROLLED_BACK,
        error=FAILURE,
        user_id=SYSTEM_USER_ID,
    )
    before = await read_schema_change_records(db=db)

    completed = await repository.complete_merge_application(
        application_id=scenario.created.application_id,
        default_branch=MAIN,
        copies=[],
        parent_id=None,
        user_id=USER_ID,
    )

    assert completed is False
    assert await read_schema_change_records(db=db) == before


async def test_marking_a_step_of_an_application_that_was_rolled_back_returns_false_and_changes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    scenario = await create_merge_scenario(db=db)
    await run_first_two_steps(db=db, scenario=scenario)
    repository = build_merge_application_repository(db=db)
    await repository.close_merge_application(
        application_id=scenario.created.application_id,
        status=SchemaChangeApplicationStatus.ROLLED_BACK,
        error=FAILURE,
        user_id=SYSTEM_USER_ID,
    )
    before = await read_schema_change_records(db=db)

    assert await repository.mark_step_running(step_id=scenario.label_step_id, at=THIRD_STEP_AT) is False
    assert await repository.mark_step_applied(step_id=scenario.model_step_id) is False

    assert await read_schema_change_records(db=db) == before


async def test_undo_merge_completion_moves_the_steps_and_their_links_back_and_deletes_the_copies_each_time_it_runs(
    db: InfrahubDatabase, empty_database: None
) -> None:
    scenario = await create_merge_scenario(db=db)
    migration_ids = await run_steps(db=db, scenario=scenario)
    before = await read_schema_change_records(db=db)
    repository = build_merge_application_repository(db=db)
    await repository.complete_merge_application(
        application_id=scenario.created.application_id,
        default_branch=MAIN,
        copies=scenario.copies,
        parent_id=scenario.main_after.id,
        user_id=USER_ID,
    )
    assert len(await read_schema_change_records(db=db)) == len(before) + 5

    first = await repository.undo_merge_completion(application_id=scenario.created.application_id)

    after_first = await read_schema_change_records(db=db)
    assert first is True
    assert without_application_status(after_first, scenario.created.application_id) == without_application_status(
        before, scenario.created.application_id
    )
    branch_operations = operation_ids(after_first, scenario.model_change.id)
    load_migration_ids = after_first[scenario.model_change.load_step_id].peers(HAS_MIGRATION)
    assert {
        position: after_first[operation_id].causes(CAUSED_MIGRATION)
        for position, operation_id in branch_operations.items()
    } == {
        0: sorted([(load_migration_ids[0], "stated"), (migration_ids[0], "stated"), (migration_ids[1], "stated")]),
        1: [],
        2: [(migration_ids[1], "derived")],
    }

    second = await repository.undo_merge_completion(application_id=scenario.created.application_id)

    assert second is True
    assert await read_schema_change_records(db=db) == after_first


@dataclass(frozen=True)
class FailedMigrationCase:
    name: str
    step_index: int
    expected_position: int | None


@dataclass(frozen=True)
class FailedMigrationData:
    step_ids: tuple[str, ...]


MIGRATION_STATUSES_BY_STEP: list[list[SchemaChangeMigrationStatus]] = [
    [SchemaChangeMigrationStatus.APPLIED, SchemaChangeMigrationStatus.FAILED, SchemaChangeMigrationStatus.RUNNING],
    [SchemaChangeMigrationStatus.APPLIED, SchemaChangeMigrationStatus.RUNNING, SchemaChangeMigrationStatus.FAILED],
    [SchemaChangeMigrationStatus.APPLIED, SchemaChangeMigrationStatus.WAITING],
    [],
]
"""The status of each migration record of each step of the merge, in the order of their position."""

FAILED_MIGRATION_CASES: list[FailedMigrationCase] = [
    FailedMigrationCase(name="failed_record_before_a_running_one", step_index=0, expected_position=1),
    FailedMigrationCase(name="running_record_before_a_failed_one", step_index=1, expected_position=1),
    FailedMigrationCase(name="every_record_waiting_or_applied", step_index=2, expected_position=None),
    FailedMigrationCase(name="step_without_migration_record", step_index=3, expected_position=None),
]


class TestGetFailedMigration:
    @pytest.fixture(scope="class")
    async def failed_migration_data(
        self, db: InfrahubDatabase, empty_database_scope_class: None
    ) -> FailedMigrationData:
        changes = [
            await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
            for _ in MIGRATION_STATUSES_BY_STEP
        ]
        merges = build_merge_application_repository(db=db)
        created = await merges.create_merge_application(
            target_branch=MAIN,
            source_branch=BRANCH,
            branched_from=BRANCHED_FROM,
            at=MERGE_AT,
            steps=[
                whole_step(change=change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT) for change in changes
            ],
            user_id=USER_ID,
        )
        records = build_schema_change_repository(db=db)
        for step_id, migration_statuses in zip(created.step_ids, MIGRATION_STATUSES_BY_STEP, strict=True):
            # The status of a migration record changes only while its step runs.
            assert await merges.mark_step_running(step_id=step_id, at=MERGE_AT)
            await records.create_migration_records(
                step_id=step_id,
                migrations=[
                    attribute_migration(migration_name=f"node.attribute.add_{position}", field_name=f"field_{position}")
                    for position in range(len(migration_statuses))
                ],
            )
            for position, status in enumerate(migration_statuses):
                await records.set_migration_records_status(
                    step_id=step_id, positions=[position], status=status, nbr_migrations_executed=None, errors=[]
                )
        return FailedMigrationData(step_ids=created.step_ids)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_MIGRATION_CASES])
    async def test_get_failed_migration_returns_the_first_record_by_position_that_failed_or_is_running(
        self, db: InfrahubDatabase, failed_migration_data: FailedMigrationData, case: FailedMigrationCase
    ) -> None:
        migration = await build_merge_application_repository(db=db).get_failed_migration(
            step_id=failed_migration_data.step_ids[case.step_index]
        )

        if case.expected_position is None:
            assert migration is None
        else:
            assert migration is not None
            assert (
                migration.position,
                migration.migration_name,
                migration.path_type,
                migration.schema_kind,
                migration.field_name,
                migration.status,
            ) == (
                case.expected_position,
                f"node.attribute.add_{case.expected_position}",
                SchemaPathType.ATTRIBUTE,
                "TestCar",
                f"field_{case.expected_position}",
                MIGRATION_STATUSES_BY_STEP[case.step_index][case.expected_position],
            )

    async def test_get_failed_migration_of_a_step_that_is_not_stored_returns_nothing(
        self, db: InfrahubDatabase, failed_migration_data: FailedMigrationData
    ) -> None:
        assert await build_merge_application_repository(db=db).get_failed_migration(step_id=MISSING_ID) is None


async def create_closed_merge(
    *,
    db: InfrahubDatabase,
    source_branch: str,
    at: Timestamp,
    status: SchemaChangeApplicationStatus,
    change: StoredChange,
) -> CreatedMergeApplication:
    """Store the application of a merge with one step, one migration record and one validation record of its own, then close it."""
    repository = build_merge_application_repository(db=db)
    created = await repository.create_merge_application(
        target_branch=MAIN,
        source_branch=source_branch,
        branched_from=BRANCHED_FROM,
        at=at,
        steps=[whole_step(change=change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT)],
        user_id=USER_ID,
    )
    await repository.mark_step_running(step_id=created.step_ids[0], at=at)
    await build_schema_change_repository(db=db).create_migration_records(
        step_id=created.step_ids[0], migrations=[attribute_migration(causes=[stated_cause(position=0)])]
    )
    await repository.create_final_validation_records(
        application_id=created.application_id, validations=validation_outcomes()[:1]
    )
    if status == SchemaChangeApplicationStatus.APPLIED:
        await repository.mark_step_applied(step_id=created.step_ids[0])
        await repository.complete_merge_application(
            application_id=created.application_id, default_branch=MAIN, copies=[], parent_id=None, user_id=USER_ID
        )
    elif status != SchemaChangeApplicationStatus.RUNNING:
        await repository.close_merge_application(
            application_id=created.application_id, status=status, error=FAILURE, user_id=USER_ID
        )
    return created


def records_under(records: dict[str, StoredSchemaChangeRecord], application_id: str) -> set[str]:
    """Return an application with its steps, their migration records, the validation records under it and what it owns."""
    step_ids = records[application_id].peers(APPLICATION_HAS_STEP)
    owned_ids = records[application_id].peers(OWNS_SCHEMA_CHANGE)
    return {
        application_id,
        *step_ids,
        *owned_ids,
        *(record_id for owned_id in owned_ids for record_id in records[owned_id].peers(HAS_OPERATION)),
        *records[application_id].peers(APPLICATION_HAS_VALIDATION),
        *(record_id for step_id in step_ids for record_id in records[step_id].peers(HAS_MIGRATION)),
        *(record_id for step_id in step_ids for record_id in records[step_id].peers(HAS_VALIDATION)),
    }


async def test_delete_unapplied_merge_applications_deletes_the_merges_of_the_branch_that_were_not_applied(
    db: InfrahubDatabase, empty_database: None
) -> None:
    change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    other_change = await store_change(db=db, branch=OTHER_BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    merges = {
        status: await create_closed_merge(db=db, source_branch=BRANCH, at=at, status=status, change=change)
        for status, at in (
            (SchemaChangeApplicationStatus.APPLIED, MERGE_AT),
            (SchemaChangeApplicationStatus.REFUSED, FIRST_STEP_AT),
            (SchemaChangeApplicationStatus.ROLLED_BACK, SECOND_STEP_AT),
            (SchemaChangeApplicationStatus.FAILED, THIRD_STEP_AT),
            (SchemaChangeApplicationStatus.RUNNING, Timestamp("2026-12-07T10:00:04.000000Z")),
        )
    }
    await create_closed_merge(
        db=db,
        source_branch=OTHER_BRANCH,
        at=MERGE_AT,
        status=SchemaChangeApplicationStatus.ROLLED_BACK,
        change=other_change,
    )
    before = await read_schema_change_records(db=db)
    expected_deleted = {
        record_id
        for status, created in merges.items()
        if status != SchemaChangeApplicationStatus.APPLIED
        for record_id in records_under(before, created.application_id)
    }
    assert len(expected_deleted) == 16

    nbr_deleted = await build_merge_application_repository(db=db).delete_unapplied_merge_applications(
        branch=BRANCH, batch_size=2
    )

    after = await read_schema_change_records(db=db)
    assert nbr_deleted == 4
    assert set(before) - set(after) == expected_deleted
    assert set(after) - set(before) == set()
    applied_merge = merges[SchemaChangeApplicationStatus.APPLIED]
    operation_id = operation_ids(before, change.id)[0]
    lost_an_edge = {change.id, operation_id}
    assert {record_id: record for record_id, record in after.items() if record_id not in lost_an_edge} == {
        record_id: before[record_id] for record_id in after if record_id not in lost_an_edge
    }
    assert sorted(after[change.id].peers(HAS_STEP)) == sorted([change.load_step_id, applied_merge.step_ids[0]])
    assert after[operation_id].causes(CAUSED_MIGRATION) == [
        (after[applied_merge.step_ids[0]].peers(HAS_MIGRATION)[0], "stated")
    ]


async def test_delete_unapplied_merge_applications_of_a_branch_without_one_deletes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    await create_closed_merge(
        db=db, source_branch=BRANCH, at=MERGE_AT, status=SchemaChangeApplicationStatus.APPLIED, change=change
    )
    before = await read_schema_change_records(db=db)

    nbr_deleted = await build_merge_application_repository(db=db).delete_unapplied_merge_applications(
        branch=BRANCH, batch_size=2
    )

    assert nbr_deleted == 0
    assert await read_schema_change_records(db=db) == before


async def test_two_repositories_of_one_branch_read_and_delete_only_the_applications_of_their_own_scope(
    db: InfrahubDatabase, empty_database: None
) -> None:
    change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    merges = build_merge_application_repository(db=db)
    rebases = build_rebase_application_repository(db=db)
    refused_merge = await create_closed_merge(
        db=db, source_branch=BRANCH, at=MERGE_AT, status=SchemaChangeApplicationStatus.REFUSED, change=change
    )
    refused_rebase = await rebases.create_merge_application(
        target_branch=BRANCH,
        source_branch=MAIN,
        branched_from=BRANCHED_FROM,
        at=MERGE_AT,
        steps=[whole_step(change=change, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH)],
        user_id=USER_ID,
    )
    assert await rebases.close_merge_application(
        application_id=refused_rebase.application_id,
        status=SchemaChangeApplicationStatus.REFUSED,
        error=REFUSAL,
        user_id=USER_ID,
    )
    before = await read_schema_change_records(db=db)
    [load_id] = {
        record_id
        for record_id, record in before.items()
        if record.label == "SchemaChangeApplication" and change.load_step_id in record.peers(APPLICATION_HAS_STEP)
    }

    for repository, created, application_type, source_branch, target_branch in (
        (merges, refused_merge, SchemaChangeApplicationType.MERGE, BRANCH, MAIN),
        (rebases, refused_rebase, SchemaChangeApplicationType.REBASE, MAIN, BRANCH),
    ):
        for record in (
            await repository.get_merge_application(branch=BRANCH, merge_at=MERGE_AT),
            await repository.get_latest_merge_application(branch=BRANCH),
        ):
            assert record is not None
            assert (
                record.application.uuid,
                record.application.application_type,
                record.application.source_branch,
                record.application.target_branch,
            ) == (created.application_id, application_type, source_branch, target_branch)
            assert tuple(step.uuid for step in record.steps) == created.step_ids
        assert await repository.get_latest_merge_application(branch=MAIN) is None
        assert await repository.delete_unapplied_merge_applications(branch=MAIN, batch_size=2) == 0

    assert await rebases.delete_unapplied_merge_applications(branch=BRANCH, batch_size=2) == 1
    without_the_rebase = await read_schema_change_records(db=db)
    assert set(before) - set(without_the_rebase) == records_under(before, refused_rebase.application_id)

    assert await merges.delete_unapplied_merge_applications(branch=BRANCH, batch_size=2) == 1
    without_both = await read_schema_change_records(db=db)
    assert set(without_the_rebase) - set(without_both) == records_under(before, refused_merge.application_id)

    assert without_both[load_id] == before[load_id]
    assert without_both[change.load_step_id] == before[change.load_step_id]
    assert without_both[change.id].peers(HAS_STEP) == [change.load_step_id]


async def test_validations_that_a_rebase_stores_in_two_writes_continue_the_positions_and_hold_no_error(
    db: InfrahubDatabase, empty_database: None
) -> None:
    rebases = build_rebase_application_repository(db=db)
    created = await rebases.create_merge_application(
        target_branch=BRANCH, source_branch=MAIN, branched_from=BRANCHED_FROM, at=MERGE_AT, steps=(), user_id=USER_ID
    )
    failed, passed, errored = validation_outcomes()

    await rebases.create_final_validation_records(application_id=created.application_id, validations=[failed, passed])
    await rebases.create_final_validation_records(application_id=created.application_id, validations=[errored, failed])

    records = await read_schema_change_records(db=db)
    validation_ids = child_ids(records, created.application_id, APPLICATION_HAS_VALIDATION)
    expected_failed, expected_passed, expected_errored = EXPECTED_VALIDATION_PROPERTIES
    assert validation_properties(records, validation_ids) == [
        expected_failed,
        expected_passed,
        {key: value for key, value in expected_errored.items() if key != "error"},
        {**expected_failed, "position": 3},
    ]


@dataclass(frozen=True)
class StoredRebases:
    main_change: StoredChange
    branch_change: StoredChange
    built_main_step: PlannedStep
    """The step of a schema change built for the default branch."""

    built_branch_step: PlannedStep
    """The step of a schema change built for `branch-1`, which leaves out its second operation."""

    applied: CreatedMergeApplication
    """An applied rebase of `branch-1` at `MERGE_AT`, with a stored and a built schema change of each of its two branches."""

    refused: CreatedMergeApplication
    """A refused rebase of `branch-1` at `THIRD_STEP_AT`, with no step."""

    records: dict[str, StoredSchemaChangeRecord]
    """Every record before the deletion: the two rebases, a rebase of `branch-2`, two merges of `branch-1` and the loads."""


class TestRebaseApplicationsOfABranch:
    """The rebases of a branch that also holds loads and merges.

    The tests run in the order written, and the last one deletes the rebases.
    """

    @pytest.fixture(scope="class")
    async def stored(self, db: InfrahubDatabase, empty_database_scope_class: None) -> StoredRebases:
        main_change = await store_change(db=db, branch=MAIN, operations=[SET_CAR_LABEL], version=1, parent_id=None)
        branch_change = await store_change(db=db, branch=BRANCH, operations=[REMOVE_COLOR], version=2, parent_id=None)
        for status, at in (
            (SchemaChangeApplicationStatus.APPLIED, MERGE_AT),
            (SchemaChangeApplicationStatus.REFUSED, FIRST_STEP_AT),
        ):
            await create_closed_merge(db=db, source_branch=BRANCH, at=at, status=status, change=branch_change)
        built_main_step = build_planned_step_of_built_change(
            direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH, operations=MODEL_OPERATIONS
        )
        built_branch_step = replace(
            build_planned_step_of_built_change(
                direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT, operations=[SET_CAR_LABEL, REMOVE_NBR_SEATS]
            ),
            operations=(SET_CAR_LABEL,),
            operation_positions=(0,),
            left_out=(
                LeftOutOperation(
                    position=1,
                    operation=REMOVE_NBR_SEATS,
                    reason=SchemaChangeLeftOutReason.ALREADY_REMOVED_ON_DEFAULT_BRANCH,
                ),
            ),
        )
        applied, _ = [
            await store_applied_rebase(
                db=db, default_branch=MAIN, branch=branch, branched_from=BRANCHED_FROM, at=MERGE_AT, steps=steps
            )
            for branch, steps in (
                (
                    BRANCH,
                    [
                        built_main_step,
                        whole_step(change=main_change, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                        built_branch_step,
                        whole_step(change=branch_change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                    ],
                ),
                (OTHER_BRANCH, [whole_step(change=main_change, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH)]),
            )
        ]
        rebases = build_rebase_application_repository(db=db)
        refused = await rebases.create_merge_application(
            target_branch=BRANCH,
            source_branch=MAIN,
            branched_from=BRANCHED_FROM,
            at=THIRD_STEP_AT,
            steps=(),
            user_id=USER_ID,
        )
        assert await rebases.close_merge_application(
            application_id=refused.application_id,
            status=SchemaChangeApplicationStatus.REFUSED,
            error=REFUSAL,
            user_id=USER_ID,
        )
        return StoredRebases(
            main_change=main_change,
            branch_change=branch_change,
            built_main_step=built_main_step,
            built_branch_step=built_branch_step,
            applied=applied,
            refused=refused,
            records=await read_schema_change_records(db=db),
        )

    async def test_application_of_a_rebase_holds_both_branches_its_time_and_the_earlier_branched_from(
        self, stored: StoredRebases
    ) -> None:
        application = stored.records[stored.applied.application_id]

        assert {
            key: value
            for key, value in application.properties.items()
            if key not in {"uuid", "created_at", "created_by", "updated_at", "updated_by"}
        } == {
            "target_branch": "branch-1",
            "application_type": "rebase",
            "source_branch": "main",
            "branched_from": "2026-12-06T09:00:00.000000Z",
            "status": "applied",
            "at": "2026-12-07T10:00:00.000000Z",
        }

    async def test_schema_change_with_no_version_is_stored_with_every_operation_under_the_application_and_without_a_branch(
        self, stored: StoredRebases
    ) -> None:
        records = stored.records
        steps = (stored.built_main_step, stored.built_branch_step)

        assert sorted(records[stored.applied.application_id].peers(OWNS_SCHEMA_CHANGE)) == sorted(
            step.schema_change.schema_change_id for step in steps
        )
        for step, step_id, summary in (
            (stored.built_main_step, stored.applied.step_ids[0], "testcar_model_update_and_2_more"),
            (stored.built_branch_step, stored.applied.step_ids[2], "testcar_label_update_and_1_more"),
        ):
            schema_change_id = step.schema_change.schema_change_id
            applied_at = step.schema_change.applied_at.to_string()
            record = records[schema_change_id]
            assert record.label == "SchemaChange"
            assert {key: value for key, value in record.properties.items() if key != "updated_at"} == {
                "uuid": schema_change_id,
                "status": "applied",
                "source": "upgrade",
                "summary": summary,
                "format_version": 1,
                "applied_at": applied_at,
                "created_at": applied_at,
                "created_by": SYSTEM_USER_ID,
                "updated_by": SYSTEM_USER_ID,
            }
            assert record.peers(HAS_STEP) == [step_id]
            assert record.peers(HAS_PARENT) == []
            assert records[step_id].properties["source_schema_change_id"] == schema_change_id
            [migration_id] = records[step_id].peers(HAS_MIGRATION)
            first_operation_id = operation_ids(records, schema_change_id)[0]
            assert records[first_operation_id].causes(CAUSED_MIGRATION) == [(migration_id, "stated")]
        branch_operations = operation_ids(records, stored.built_branch_step.schema_change.schema_change_id)
        applied_at = stored.built_branch_step.schema_change.applied_at.to_string()
        assert [
            {key: value for key, value in records[branch_operations[position]].properties.items() if key != "uuid"}
            for position in sorted(branch_operations)
        ] == [
            {
                "position": 0,
                "operation_type": "node_property",
                "kind": "TestCar",
                "property_name": "label",
                "value": '"Car"',
                "created_at": applied_at,
                "created_by": SYSTEM_USER_ID,
            },
            {
                "position": 1,
                "operation_type": "element_remove",
                "kind": "TestCar",
                "section": "attributes",
                "element_name": "nbr_seats",
                "created_at": applied_at,
                "created_by": SYSTEM_USER_ID,
            },
        ]

    async def test_read_through_a_step_gives_an_owned_schema_change_the_branch_whose_schema_it_changed(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        schema_changes = await build_schema_change_history_reader(db=db).list_step_schema_changes(
            step_ids=stored.applied.step_ids
        )

        assert [
            (schema_changes[step_id].uuid, schema_changes[step_id].branch, schema_changes[step_id].version)
            for step_id in stored.applied.step_ids
        ] == [
            (stored.built_main_step.schema_change.schema_change_id, "main", None),
            (stored.main_change.id, "main", 1),
            (stored.built_branch_step.schema_change.schema_change_id, "branch-1", None),
            (stored.branch_change.id, "branch-1", 2),
        ]

    async def test_reads_of_the_schema_changes_of_a_branch_leave_out_the_owned_ones(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        reader = build_schema_change_history_reader(db=db)
        ids = [
            stored.main_change.id,
            stored.branch_change.id,
            stored.built_main_step.schema_change.schema_change_id,
            stored.built_branch_step.schema_change.schema_change_id,
        ]

        pages = {
            branch: await reader.list_schema_changes(branch=branch, limit=10, offset=0, ids=ids)
            for branch in (MAIN, BRANCH)
        }
        applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
            ranges=[AppliedSchemaChangeRange(branch=branch) for branch in (MAIN, BRANCH)]
        )

        expected = {MAIN: stored.main_change, BRANCH: stored.branch_change}
        assert {
            branch: (page.count, [entry.schema_change.uuid for entry in page.entries]) for branch, page in pages.items()
        } == {branch: (1, [change.id]) for branch, change in expected.items()}
        assert {branch: changes.schema_changes for branch, changes in applied.items()} == {
            branch: (change.stored,) for branch, change in expected.items()
        }

    async def test_history_of_an_owned_schema_change_holds_the_rebase_only_when_it_changed_the_rebased_branch(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        reader = build_schema_change_history_reader(db=db)
        main_id = stored.built_main_step.schema_change.schema_change_id
        branch_id = stored.built_branch_step.schema_change.schema_change_id
        [migration_id] = stored.records[stored.applied.step_ids[2]].peers(HAS_MIGRATION)

        steps = await reader.list_schema_change_steps(schema_change_ids=[main_id, branch_id], limit=10, offset=0)
        migrations = await reader.list_operation_migrations(
            operations=[
                SchemaOperationKey(schema_change_id=schema_change_id, position=0)
                for schema_change_id in (main_id, branch_id)
            ],
            limit=10,
            offset=0,
        )

        assert {
            schema_change_id: (page.count, [entry.step.uuid for entry in page.steps])
            for schema_change_id, page in steps.items()
        } == {main_id: (0, []), branch_id: (1, [stored.applied.step_ids[2]])}
        assert {
            key.schema_change_id: (page.count, [link.migration.uuid for link in page.links])
            for key, page in migrations.items()
        } == {main_id: (0, []), branch_id: (1, [migration_id])}

    async def test_built_schema_change_is_not_stored_when_the_schema_change_of_another_step_is_not_stored(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        missing = replace(
            stored.branch_change, stored=replace(stored.branch_change.stored, schema_change_id=MISSING_ID)
        )
        before = await read_schema_change_records(db=db)

        with pytest.raises(QueryError, match=QUERY_ERROR):
            await build_rebase_application_repository(db=db).create_merge_application(
                target_branch=BRANCH,
                source_branch=MAIN,
                branched_from=BRANCHED_FROM,
                at=MERGE_AT,
                steps=[
                    build_planned_step_of_built_change(
                        direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH, operations=[SET_CAR_LABEL]
                    ),
                    whole_step(change=missing, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                ],
                user_id=USER_ID,
            )

        assert await read_schema_change_records(db=db) == before

    async def test_read_of_the_rebase_of_a_branch_starts_from_the_index_on_the_target_branch(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        await refresh_planner_statistics(db=db)
        query = MergeApplicationQuery(
            scope=build_rebase_application_repository(db=db).scope, branch_name=BRANCH, merge_at=None, not_before=None
        )

        plan_operators = await explain_plan_operators(db=db, query=query)

        operator_types = [operator.partition(": ")[0] for operator in plan_operators]
        target_branch_seeks = [
            operator
            for operator in plan_operators
            if "IndexSeek" in operator.partition(": ")[0] and "SchemaChangeApplication(target_branch)" in operator
        ]
        assert len(target_branch_seeks) == 1, plan_operators
        assert [
            operator_type
            for operator_type in operator_types
            if operator_type.startswith(("AllNodesScan", "AllRelationshipsScan", "NodeByLabelScan"))
        ] == [], plan_operators
        record = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=BRANCH)
        assert record is not None
        assert record.application.uuid == stored.refused.application_id

    async def test_schema_change_given_to_the_branch_is_not_owned_and_the_other_ones_are_left_as_they_are(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        given_id = stored.built_branch_step.schema_change.schema_change_id
        application_id = stored.applied.application_id
        given = stored.records[given_id]
        application = stored.records[application_id]

        await build_rebase_application_repository(db=db).give_built_schema_changes_to_branch(
            application_id=application_id, schema_change_ids=[given_id, stored.main_change.id], branch=BRANCH
        )

        assert await read_schema_change_records(db=db) == {
            **stored.records,
            given_id: replace(given, properties={**given.properties, "branch": "branch-1"}),
            application_id: replace(
                application,
                edges=tuple(edge for edge in application.edges if edge[:2] != (OWNS_SCHEMA_CHANGE, given_id)),
            ),
        }

    async def test_delete_merge_applications_deletes_the_rebases_of_the_branch_with_the_schema_changes_that_they_own(
        self, db: InfrahubDatabase, stored: StoredRebases
    ) -> None:
        """The schema change that the test before this one gave to the branch is kept."""
        before = await read_schema_change_records(db=db)
        expected_deleted = records_under(before, stored.applied.application_id) | {stored.refused.application_id}
        assert Counter(before[record_id].label for record_id in expected_deleted) == {
            "SchemaChangeApplication": 2,
            "SchemaChangeStep": 4,
            "SchemaChangeMigration": 4,
            "SchemaChangeValidation": 5,
            "SchemaChange": 1,
            "SchemaChangeOperation": len(MODEL_OPERATIONS),
        }

        nbr_deleted = await build_rebase_application_repository(db=db).delete_merge_applications(
            branch=BRANCH, batch_size=2
        )

        assert nbr_deleted == 2
        assert await read_schema_change_records(db=db) == {
            record_id: replace(record, edges=tuple(edge for edge in record.edges if edge[1] not in expected_deleted))
            for record_id, record in before.items()
            if record_id not in expected_deleted
        }


@dataclass(frozen=True)
class StoredMerges:
    earlier: CreatedMergeApplication
    """A rolled-back merge of `branch-1` at `MERGE_AT`."""

    later: CreatedMergeApplication
    """A failed merge of `branch-1` at `THIRD_STEP_AT`, with two steps, of which the second one never started."""

    other: CreatedMergeApplication
    """An applied merge of `branch-2` at `MERGE_AT`."""


@dataclass(frozen=True)
class NoMergeCase:
    name: str
    source_branch: str
    merge_at: Timestamp


NO_MERGE_CASES: list[NoMergeCase] = [
    NoMergeCase(name="another_timestamp", source_branch=BRANCH, merge_at=SECOND_STEP_AT),
    NoMergeCase(name="timestamp_of_a_merge_of_another_branch", source_branch=OTHER_BRANCH, merge_at=THIRD_STEP_AT),
    NoMergeCase(name="branch_without_a_merge", source_branch="branch-3", merge_at=MERGE_AT),
]


class TestGetMergeApplication:
    @pytest.fixture(scope="class")
    async def stored_merges(self, db: InfrahubDatabase, empty_database_scope_class: None) -> StoredMerges:
        change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
        second_change = await store_change(
            db=db, branch=BRANCH, operations=[REMOVE_COLOR], version=2, parent_id=change.id
        )
        other_change = await store_change(
            db=db, branch=OTHER_BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None
        )
        earlier = await create_closed_merge(
            db=db, source_branch=BRANCH, at=MERGE_AT, status=SchemaChangeApplicationStatus.ROLLED_BACK, change=change
        )
        repository = build_merge_application_repository(db=db)
        later = await repository.create_merge_application(
            target_branch=MAIN,
            source_branch=BRANCH,
            branched_from=BRANCHED_FROM,
            at=THIRD_STEP_AT,
            steps=[
                whole_step(change=second_change, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                whole_step(change=change, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
            ],
            user_id=USER_ID,
        )
        await repository.mark_step_running(step_id=later.step_ids[0], at=Timestamp("2026-12-07T10:00:04.000000Z"))
        await repository.close_merge_application(
            application_id=later.application_id,
            status=SchemaChangeApplicationStatus.FAILED,
            error=FAILURE,
            user_id=USER_ID,
        )
        other = await create_closed_merge(
            db=db,
            source_branch=OTHER_BRANCH,
            at=MERGE_AT,
            status=SchemaChangeApplicationStatus.APPLIED,
            change=other_change,
        )
        return StoredMerges(earlier=earlier, later=later, other=other)

    async def test_get_merge_application_returns_the_merge_of_the_branch_at_the_timestamp_with_its_steps_in_order(
        self, db: InfrahubDatabase, stored_merges: StoredMerges
    ) -> None:
        record = await build_merge_application_repository(db=db).get_merge_application(
            branch=BRANCH, merge_at=THIRD_STEP_AT
        )

        assert record is not None
        assert (
            record.application.uuid,
            record.application.target_branch,
            record.application.source_branch,
            record.application.status,
            record.application.at,
            record.application.error,
        ) == (
            stored_merges.later.application_id,
            "main",
            "branch-1",
            SchemaChangeApplicationStatus.FAILED,
            "2026-12-07T10:00:03.000000Z",
            FAILURE,
        )
        assert [(step.uuid, step.position, step.direction, step.status, step.at) for step in record.steps] == [
            (
                stored_merges.later.step_ids[0],
                0,
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                SchemaChangeStepStatus.FAILED,
                "2026-12-07T10:00:04.000000Z",
            ),
            (
                stored_merges.later.step_ids[1],
                1,
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                SchemaChangeStepStatus.NOT_REACHED,
                None,
            ),
        ]
        assert record.step_timestamps == (Timestamp("2026-12-07T10:00:04.000000Z"),)

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in NO_MERGE_CASES])
    async def test_get_merge_application_returns_nothing_for_another_branch_or_timestamp(
        self, db: InfrahubDatabase, stored_merges: StoredMerges, case: NoMergeCase
    ) -> None:
        record = await build_merge_application_repository(db=db).get_merge_application(
            branch=case.source_branch, merge_at=case.merge_at
        )

        assert record is None

    async def test_get_merge_application_tells_two_merges_of_one_branch_apart_by_their_timestamp(
        self, db: InfrahubDatabase, stored_merges: StoredMerges
    ) -> None:
        record = await build_merge_application_repository(db=db).get_merge_application(branch=BRANCH, merge_at=MERGE_AT)

        assert record is not None
        assert record.application.uuid == stored_merges.earlier.application_id
        assert [step.uuid for step in record.steps] == list(stored_merges.earlier.step_ids)
        assert record.step_timestamps == (MERGE_AT,)

    async def test_get_latest_merge_application_returns_the_most_recent_merge_of_the_branch_whatever_its_status(
        self, db: InfrahubDatabase, stored_merges: StoredMerges
    ) -> None:
        record = await build_merge_application_repository(db=db).get_latest_merge_application(branch=BRANCH)

        assert record is not None
        assert record.application.uuid == stored_merges.later.application_id
        assert record.application.status == SchemaChangeApplicationStatus.FAILED
        assert [step.uuid for step in record.steps] == list(stored_merges.later.step_ids)

    async def test_get_latest_merge_application_returns_nothing_for_a_branch_without_a_merge(
        self, db: InfrahubDatabase, stored_merges: StoredMerges
    ) -> None:
        assert await build_merge_application_repository(db=db).get_latest_merge_application(branch="branch-3") is None

    async def test_get_latest_merge_application_reads_only_the_merges_of_the_branch(
        self, db: InfrahubDatabase, stored_merges: StoredMerges
    ) -> None:
        record = await build_merge_application_repository(db=db).get_latest_merge_application(branch=OTHER_BRANCH)

        assert record is not None
        assert record.application.uuid == stored_merges.other.application_id
        assert record.application.status == SchemaChangeApplicationStatus.APPLIED


async def test_get_latest_merge_application_leaves_out_the_merges_from_before_a_branch_with_the_name_was_created(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_merge_application_repository(db=db)
    change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    earlier = await create_closed_merge(
        db=db, source_branch=BRANCH, at=MERGE_AT, status=SchemaChangeApplicationStatus.APPLIED, change=change
    )
    latest_before_the_branch = await repository.get_latest_merge_application(branch=BRANCH)

    await Branch(name=BRANCH, created_at=SECOND_STEP_AT.to_string()).save(db=db)
    latest_after_the_branch = await repository.get_latest_merge_application(branch=BRANCH)
    later = await create_closed_merge(
        db=db, source_branch=BRANCH, at=THIRD_STEP_AT, status=SchemaChangeApplicationStatus.ROLLED_BACK, change=change
    )
    latest_after_its_merge = await repository.get_latest_merge_application(branch=BRANCH)

    assert latest_before_the_branch is not None
    assert latest_before_the_branch.application.uuid == earlier.application_id
    assert latest_after_the_branch is None
    assert latest_after_its_merge is not None
    assert latest_after_its_merge.application.uuid == later.application_id


async def test_get_latest_merge_application_returns_an_earlier_merge_while_the_branch_with_the_name_is_being_deleted(
    db: InfrahubDatabase, empty_database: None
) -> None:
    change = await store_change(db=db, branch=BRANCH, operations=[SET_CAR_LABEL], version=1, parent_id=None)
    earlier = await create_closed_merge(
        db=db, source_branch=BRANCH, at=MERGE_AT, status=SchemaChangeApplicationStatus.APPLIED, change=change
    )
    await Branch(name=BRANCH, created_at=SECOND_STEP_AT.to_string(), status=BranchStatus.DELETING).save(db=db)

    record = await build_merge_application_repository(db=db).get_latest_merge_application(branch=BRANCH)

    assert record is not None
    assert record.application.uuid == earlier.application_id
