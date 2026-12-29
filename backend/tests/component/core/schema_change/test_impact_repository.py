from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeImpactStatus,
    SchemaChangeImpactType,
    SchemaChangeInvalidOperationReason,
)
from infrahub.core.schema_change.factory import (
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.impact.impact_builder import ImpactCalculationFacts
from infrahub.core.schema_change.models import SchemaChangeImpact, StagedOperationProblem
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import (
    BUILT_IMPACT_NBR_OPERATIONS,
    BUILT_IMPACT_SCHEMA_HASH,
    BUILT_IMPACT_SUMMARY,
    NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE,
    NO_RESOLUTION_HASH,
    STAGING_USER_ID,
    WAITING_WRITE_DEADLINE_SECONDS,
    build_built_impact,
    seed_impact_with_steps,
    stage_with_completed_impact,
    staged_record_ids,
    store_applied_schema_change,
    wait_for_a_blocked_transaction,
)
from tests.helpers.schema_change import (
    build_seeded_operations,
    count_schema_change_records,
    read_schema_change_records,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from infrahub.core.schema_change.impact.impact_builder import BuiltImpact
    from infrahub.core.schema_change.impact_repository import SchemaChangeImpactRepository
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.database import InfrahubDatabase
    from tests.helpers.schema_change import StoredSchemaChangeRecord

BRANCH_NAME = "staging-branch"
OTHER_BRANCH_NAME = "other-branch"
RECALCULATING_USER_ID = "a1b2c3d4-0000-4000-8000-000000000002"
TASK_ID = "0d9f6c1e-3333-4b7a-8e21-6f5a4c3b2a10"
MISSING_ID = "5c8e1f2d-7a3b-4e96-8d10-b2f4a6c9e357"
NBR_FAILING_NODES = SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES + 1
FAILING_NODE_IDS = tuple(f"node-{index:04d}" for index in range(NBR_FAILING_NODES))
CALCULATION_ERROR = "The validations of the staged schema change could not run"
SCHEMA_ERROR = "TestCar: the attribute color is used by the uniqueness constraint and cannot be removed"
INVALID_OPERATIONS = (
    StagedOperationProblem(position=0, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None),
    StagedOperationProblem(
        position=2, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value={"label": "Colour"}
    ),
)
RECORD_OWN_FIELDS = frozenset({"uuid", "created_at", "updated_at"})


def _operations() -> list[SchemaOperation]:
    return build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)


def _facts() -> ImpactCalculationFacts:
    return ImpactCalculationFacts(
        calculated_at=Timestamp(), branched_from=Timestamp(), schema_hash=BUILT_IMPACT_SCHEMA_HASH
    )


def _built(staged: StagedSchemaChange) -> BuiltImpact:
    return build_built_impact(
        schema_change_id=staged.schema_change_id, operations=_operations(), failing_node_ids=FAILING_NODE_IDS
    )


def _described(record: StoredSchemaChangeRecord) -> dict[str, object]:
    """Return the properties of a record without its ID and the times of its writes."""
    return {key: value for key, value in record.properties.items() if key not in RECORD_OWN_FIELDS}


def _by_position(records: dict[str, StoredSchemaChangeRecord], record_ids: list[str]) -> list[str]:
    return sorted(record_ids, key=lambda record_id: str(records[record_id].properties["position"]))


async def _stage(db: InfrahubDatabase, branch: str = BRANCH_NAME) -> StagedSchemaChange:
    staged = await build_schema_change_repository(db=db).stage_schema_change(
        branch=branch, operations=_operations(), at=Timestamp(), user_id=STAGING_USER_ID
    )
    assert staged is not None
    return staged


@dataclass(frozen=True)
class CompletedImpact:
    staged: StagedSchemaChange
    staged_at: Timestamp
    facts: ImpactCalculationFacts
    completed: bool
    applied_schema_change_id: str
    """An applied schema change of the same branch, which has no impact."""

    records: dict[str, StoredSchemaChangeRecord]
    """Every record after the completion, by UUID."""

    @property
    def step_id(self) -> str:
        (step_id,) = self.records[self.staged.impact_id].peers(SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_STEP.value)
        return step_id

    def operation_id(self, position: int) -> str:
        operation_ids = self.records[self.staged.schema_change_id].peers(
            SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value
        )
        (operation_id,) = [
            operation_id
            for operation_id in operation_ids
            if self.records[operation_id].properties["position"] == position
        ]
        return operation_id


class TestCompleteImpact:
    """Reads one completed impact of a staged schema change; no method writes."""

    @pytest.fixture(scope="class")
    async def completed(self, db: InfrahubDatabase, empty_database_scope_class: None) -> CompletedImpact:
        applied = await store_applied_schema_change(
            repository=build_schema_change_repository(db=db),
            branch=BRANCH_NAME,
            operations=build_seeded_operations(nbr_operations=1),
            version=1,
        )
        staged_at = Timestamp()
        staged = await build_schema_change_repository(db=db).stage_schema_change(
            branch=BRANCH_NAME, operations=_operations(), at=staged_at, user_id=STAGING_USER_ID
        )
        assert staged is not None
        facts = _facts()
        completed = await build_schema_change_impact_repository(db=db).complete_impact(
            impact_id=staged.impact_id, built=_built(staged), facts=facts, invalid_operations=(), schema_error=None
        )
        return CompletedImpact(
            staged=staged,
            staged_at=staged_at,
            facts=facts,
            completed=completed,
            applied_schema_change_id=applied.schema_change_id,
            records=await read_schema_change_records(db=db),
        )

    async def test_completion_sets_the_impact_to_done_with_what_the_calculation_read(
        self, completed: CompletedImpact
    ) -> None:
        impact = completed.records[completed.staged.impact_id]

        assert completed.completed is True
        assert impact.properties == {
            "uuid": completed.staged.impact_id,
            "impact_type": SchemaChangeImpactType.STAGED.value,
            "branch": BRANCH_NAME,
            "status": SchemaChangeImpactStatus.DONE.value,
            "calculated_at": completed.facts.calculated_at.to_string(),
            "calculated_by": STAGING_USER_ID,
            "branched_from": completed.facts.branched_from.to_string(),
            "schema_hash": BUILT_IMPACT_SCHEMA_HASH,
            "invalid_operations": "[]",
            "resolutions_hash": NO_RESOLUTION_HASH,
            "refusals": [],
        }
        assert completed.facts.calculated_at.to_string() != completed.staged_at.to_string()

    async def test_completion_stores_one_direct_step_linked_to_the_impact_and_the_staged_change(
        self, completed: CompletedImpact
    ) -> None:
        step = completed.records[completed.step_id]

        assert step.label == "SchemaChangeStep"
        assert _described(step) == {
            "position": 0,
            "direction": "direct",
            "status": "would_fail",
            "summary": BUILT_IMPACT_SUMMARY,
            "source_schema_change_id": completed.staged.schema_change_id,
            "left_out_operations": "[]",
        }
        assert completed.records[completed.staged.schema_change_id].peers(
            SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value
        ) == [completed.step_id]
        assert len(completed.records) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE + len(
            ["applied schema change", "operation", "application", "step"]
        )

    async def test_completion_stores_the_planned_migrations_with_their_counts_and_their_causes(
        self, completed: CompletedImpact
    ) -> None:
        records = completed.records
        first_id, second_id = _by_position(
            records, records[completed.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_MIGRATION.value)
        )

        assert _described(records[first_id]) == {
            "position": 0,
            "migration_name": "node.attribute.add",
            "path_type": "attribute",
            "schema_kind": "TestCar",
            "field_name": "color",
            "status": "planned",
            "errors": [],
            "kind_counts": (
                '[{"kind": "ProfileTestCar", "node_count": 3, "deleted_count": 3}, '
                '{"kind": "TestCar", "node_count": 12, "deleted_count": 0}]'
            ),
        }
        assert _described(records[second_id]) == {
            "position": 1,
            "migration_name": "attribute.kind.update",
            "path_type": "attribute",
            "schema_kind": "TestCar",
            "field_name": "name",
            "status": "planned",
            "errors": [],
            "kind_counts": "[]",
        }
        caused_migration = SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_MIGRATION.value
        assert [records[completed.operation_id(position)].causes(caused_migration) for position in range(3)] == [
            [(first_id, "stated")],
            [(second_id, "stated")],
            [(first_id, "derived")],
        ]

    async def test_completion_stores_the_validations_with_their_failing_nodes_and_their_causes(
        self, completed: CompletedImpact
    ) -> None:
        records = completed.records
        failed_id, passed_id = _by_position(
            records, records[completed.step_id].peers(SchemaChangeEdgeType.SCHEMA_STEP_HAS_VALIDATION.value)
        )
        stored_node_ids = list(FAILING_NODE_IDS[:SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES])

        assert _described(records[failed_id]) == {
            "position": 0,
            "constraint_name": "attribute.optional.update",
            "path_type": "attribute",
            "schema_kind": "TestCar",
            "field_name": "color",
            "property_name": "optional",
            "result": "failed",
            "failing_nodes_total": NBR_FAILING_NODES,
            "failing_node_ids": stored_node_ids,
            "failing_node_details": [f"The node {node_id} has no color" for node_id in stored_node_ids],
        }
        assert _described(records[passed_id]) == {
            "position": 1,
            "constraint_name": "attribute.kind.update",
            "path_type": "attribute",
            "schema_kind": "TestCar",
            "field_name": "name",
            "result": "passed",
            "failing_nodes_total": 0,
            "failing_node_ids": [],
            "failing_node_details": [],
        }
        caused_validation = SchemaChangeEdgeType.SCHEMA_OPERATION_CAUSED_VALIDATION.value
        assert [records[completed.operation_id(position)].causes(caused_validation) for position in range(3)] == [
            [(failed_id, "stated")],
            [(passed_id, "derived")],
            [(passed_id, "stated")],
        ]

    async def test_get_impact_returns_the_completed_impact(
        self, db: InfrahubDatabase, completed: CompletedImpact
    ) -> None:
        impact = await build_schema_change_impact_repository(db=db).get_impact(impact_id=completed.staged.impact_id)

        assert impact == SchemaChangeImpact(
            uuid=completed.staged.impact_id,
            impact_type=SchemaChangeImpactType.STAGED,
            branch=BRANCH_NAME,
            status=SchemaChangeImpactStatus.DONE,
            calculated_at=completed.facts.calculated_at.to_string(),
            calculated_by=STAGING_USER_ID,
            resolutions_hash=NO_RESOLUTION_HASH,
            refusals=(),
            branched_from=completed.facts.branched_from.to_string(),
            schema_hash=BUILT_IMPACT_SCHEMA_HASH,
        )

    async def test_get_impact_of_an_id_that_is_not_stored_returns_none(
        self, db: InfrahubDatabase, completed: CompletedImpact
    ) -> None:
        assert await build_schema_change_impact_repository(db=db).get_impact(impact_id=MISSING_ID) is None

    async def test_get_schema_change_impacts_returns_the_impact_of_each_schema_change_that_has_one(
        self, db: InfrahubDatabase, completed: CompletedImpact
    ) -> None:
        repository = build_schema_change_impact_repository(db=db)

        impacts = await repository.get_schema_change_impacts(
            schema_change_ids=[completed.staged.schema_change_id, completed.applied_schema_change_id, MISSING_ID]
        )

        assert impacts == {
            completed.staged.schema_change_id: await repository.get_impact(impact_id=completed.staged.impact_id)
        }
        assert impacts[completed.staged.schema_change_id].status is SchemaChangeImpactStatus.DONE

    async def test_get_schema_change_impacts_of_no_schema_change_returns_nothing(
        self, db: InfrahubDatabase, completed: CompletedImpact
    ) -> None:
        assert await build_schema_change_impact_repository(db=db).get_schema_change_impacts(schema_change_ids=[]) == {}


async def test_get_schema_change_impacts_of_a_schema_change_linked_to_two_impacts_raises(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    await seed_impact_with_steps(
        db=db,
        branch=BRANCH_NAME,
        steps=[],
        calculated_at=Timestamp(),
        branched_from=Timestamp(),
        impact_type="staged",
        schema_change_id=staged.schema_change_id,
    )

    with pytest.raises(
        ValueError, match=f"^The schema change {staged.schema_change_id} is linked to more than one impact$"
    ):
        await build_schema_change_impact_repository(db=db).get_schema_change_impacts(
            schema_change_ids=[staged.schema_change_id]
        )


@dataclass(frozen=True)
class ReplacedImpact:
    staged: StagedSchemaChange
    replaced_record_ids: list[str]
    """The first impact of the branch, its step and the records of the step."""

    other_branch_before: dict[str, StoredSchemaChangeRecord]
    """The records of the staged change of the other branch before the replacement."""

    applied_schema_change_id: str
    replaced_at: Timestamp
    new_impact_id: str | None


@dataclass(frozen=True)
class NotStagedCase:
    name: str
    """Which schema change the replacement names: an applied one of the branch, one that is not stored, or the staged one of the other branch."""


NOT_STAGED_CASES = [NotStagedCase(name="applied"), NotStagedCase(name="missing"), NotStagedCase(name="other_branch")]


class TestReplaceStagedImpact:
    """Replaces the completed impact of a branch next to that of another branch; the fixture does the replacement."""

    @pytest.fixture(scope="class")
    async def replaced(self, db: InfrahubDatabase, empty_database_scope_class: None) -> ReplacedImpact:
        applied = await store_applied_schema_change(
            repository=build_schema_change_repository(db=db),
            branch=BRANCH_NAME,
            operations=build_seeded_operations(nbr_operations=1),
            version=1,
        )
        other = await stage_with_completed_impact(db=db, branch=OTHER_BRANCH_NAME, operations=_operations())
        staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=_operations())
        records = await read_schema_change_records(db=db)
        other_record_ids = staged_record_ids(records=records, staged=other)
        kept_ids = {
            staged.schema_change_id,
            *records[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
        }
        replaced_at = Timestamp()
        new_impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact_for_recalculation(
            branch=BRANCH_NAME,
            schema_change_id=staged.schema_change_id,
            at=replaced_at,
            user_id=RECALCULATING_USER_ID,
        )
        return ReplacedImpact(
            staged=staged,
            replaced_record_ids=[
                record_id
                for record_id in staged_record_ids(records=records, staged=staged)
                if record_id not in kept_ids
            ],
            other_branch_before={record_id: records[record_id] for record_id in other_record_ids},
            applied_schema_change_id=applied.schema_change_id,
            replaced_at=replaced_at,
            new_impact_id=new_impact_id,
        )

    async def test_replacement_deletes_the_impact_of_the_branch_with_its_step_and_records(
        self, db: InfrahubDatabase, replaced: ReplacedImpact
    ) -> None:
        nbr_impact_records = len(["impact", "step", "migration", "migration", "validation", "validation"])

        assert len(replaced.replaced_record_ids) == nbr_impact_records
        assert await count_schema_change_records(db=db, uuids=replaced.replaced_record_ids) == 0

    async def test_replacement_creates_a_waiting_impact_linked_to_the_staged_change(
        self, db: InfrahubDatabase, replaced: ReplacedImpact
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert replaced.new_impact_id is not None
        assert replaced.new_impact_id != replaced.staged.impact_id
        impact = records[replaced.new_impact_id]
        assert impact.properties == {
            "uuid": replaced.new_impact_id,
            "impact_type": SchemaChangeImpactType.STAGED.value,
            "branch": BRANCH_NAME,
            "status": SchemaChangeImpactStatus.WAITING.value,
            "calculated_at": replaced.replaced_at.to_string(),
            "calculated_by": RECALCULATING_USER_ID,
            "resolutions_hash": NO_RESOLUTION_HASH,
            "refusals": [],
            "invalid_operations": "[]",
        }
        assert impact.edges == (
            (SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_SCHEMA_CHANGE.value, replaced.staged.schema_change_id, ""),
        )
        assert records[replaced.staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_STEP.value) == []
        assert (
            len(records[replaced.staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value))
            == BUILT_IMPACT_NBR_OPERATIONS
        )

    async def test_replacement_keeps_the_impact_of_another_branch_with_its_step_and_records(
        self, db: InfrahubDatabase, replaced: ReplacedImpact
    ) -> None:
        records = await read_schema_change_records(db=db)

        assert len(replaced.other_branch_before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE
        assert {
            record_id: record for record_id, record in records.items() if record_id in replaced.other_branch_before
        } == replaced.other_branch_before

    @pytest.mark.parametrize("case", NOT_STAGED_CASES, ids=lambda case: case.name)
    async def test_replacement_for_a_schema_change_that_is_not_staged_on_the_branch_writes_nothing(
        self, db: InfrahubDatabase, replaced: ReplacedImpact, case: NotStagedCase
    ) -> None:
        before = await read_schema_change_records(db=db)
        (other_branch_schema_change_id,) = [
            record_id for record_id, record in replaced.other_branch_before.items() if record.label == "SchemaChange"
        ]
        schema_change_id = {
            "applied": replaced.applied_schema_change_id,
            "missing": MISSING_ID,
            "other_branch": other_branch_schema_change_id,
        }[case.name]

        new_impact_id = await build_schema_change_impact_repository(db=db).replace_staged_impact_for_recalculation(
            branch=BRANCH_NAME,
            schema_change_id=schema_change_id,
            at=Timestamp(),
            user_id=RECALCULATING_USER_ID,
        )

        assert new_impact_id is None
        assert await read_schema_change_records(db=db) == before


async def test_completion_with_invalid_operations_stores_them_with_no_step(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)
    facts = _facts()

    completed = await repository.complete_impact(
        impact_id=staged.impact_id, built=None, facts=facts, invalid_operations=INVALID_OPERATIONS, schema_error=None
    )

    impact = await repository.get_impact(impact_id=staged.impact_id)
    assert completed is True
    assert impact is not None
    assert (impact.status, impact.invalid_operations, impact.schema_error) == (
        SchemaChangeImpactStatus.DONE,
        INVALID_OPERATIONS,
        None,
    )
    assert (impact.calculated_at, impact.branched_from, impact.schema_hash) == (
        facts.calculated_at.to_string(),
        facts.branched_from.to_string(),
        BUILT_IMPACT_SCHEMA_HASH,
    )
    records = await read_schema_change_records(db=db)
    assert records[staged.impact_id].peers(SchemaChangeEdgeType.SCHEMA_IMPACT_HAS_STEP.value) == []
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


async def test_completion_with_a_schema_error_stores_it_with_no_step(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)

    completed = await repository.complete_impact(
        impact_id=staged.impact_id, built=None, facts=_facts(), invalid_operations=(), schema_error=SCHEMA_ERROR
    )

    impact = await repository.get_impact(impact_id=staged.impact_id)
    assert completed is True
    assert impact is not None
    assert (impact.status, impact.invalid_operations, impact.schema_error) == (
        SchemaChangeImpactStatus.DONE,
        (),
        SCHEMA_ERROR,
    )
    records = await read_schema_change_records(db=db)
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


async def test_completion_and_failure_write_nothing_when_the_impact_was_replaced(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)
    new_impact_id = await repository.replace_staged_impact_for_recalculation(
        branch=BRANCH_NAME,
        schema_change_id=staged.schema_change_id,
        at=Timestamp(),
        user_id=RECALCULATING_USER_ID,
    )
    before = await read_schema_change_records(db=db)

    completed = await repository.complete_impact(
        impact_id=staged.impact_id, built=_built(staged), facts=_facts(), invalid_operations=(), schema_error=None
    )
    failed = await repository.fail_impact(impact_id=staged.impact_id, error=CALCULATION_ERROR)

    assert (completed, failed) == (False, False)
    assert new_impact_id in before
    assert await read_schema_change_records(db=db) == before


async def test_completion_and_failure_write_nothing_when_the_staged_change_was_replaced(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)
    before = await read_schema_change_records(db=db)

    completed = await repository.complete_impact(
        impact_id=staged.impact_id, built=_built(staged), facts=_facts(), invalid_operations=(), schema_error=None
    )
    failed = await repository.fail_impact(impact_id=staged.impact_id, error=CALCULATION_ERROR)

    assert (completed, failed) == (False, False)
    assert await read_schema_change_records(db=db) == before


async def test_failure_sets_the_waiting_impact_to_failed_with_the_error(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)
    before = await repository.get_impact(impact_id=staged.impact_id)

    failed = await repository.fail_impact(impact_id=staged.impact_id, error=CALCULATION_ERROR)

    impact = await repository.get_impact(impact_id=staged.impact_id)
    assert failed is True
    assert before is not None
    assert impact is not None
    assert (before.status, before.error) == (SchemaChangeImpactStatus.WAITING, None)
    assert (impact.status, impact.error) == (SchemaChangeImpactStatus.FAILED, CALCULATION_ERROR)
    assert (impact.calculated_at, impact.schema_hash) == (before.calculated_at, None)


async def test_only_running_staged_impacts_store_the_calculation_stage(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_impact_repository(db=db)
    replaced = await _stage(db=db)
    staged = await _stage(db=db)
    stage = "Running the validations"
    assert not await repository.set_impact_stage(impact_id=replaced.impact_id, stage=stage)
    assert await repository.set_impact_stage(impact_id=staged.impact_id, stage=stage)
    running = await repository.get_impact(impact_id=staged.impact_id)
    assert running is not None
    assert running.stage == stage

    assert await repository.complete_impact(
        impact_id=staged.impact_id, built=_built(staged), facts=_facts(), invalid_operations=(), schema_error=None
    )
    assert not await repository.set_impact_stage(impact_id=staged.impact_id, stage=stage)
    completed = await repository.get_impact(impact_id=staged.impact_id)
    assert completed is not None
    assert (completed.status, completed.stage) == (SchemaChangeImpactStatus.DONE, None)

    other = await _stage(db=db, branch=OTHER_BRANCH_NAME)
    assert await repository.fail_impact(impact_id=other.impact_id, error=CALCULATION_ERROR)
    assert not await repository.set_impact_stage(impact_id=other.impact_id, stage=stage)
    failed = await repository.get_impact(impact_id=other.impact_id)
    assert failed is not None
    assert (failed.status, failed.stage) == (SchemaChangeImpactStatus.FAILED, None)


async def test_task_of_a_calculation_is_stored_on_the_running_impact(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)
    repository = build_schema_change_impact_repository(db=db)
    before = await repository.get_impact(impact_id=staged.impact_id)

    stored = await repository.set_impact_task_id(impact_id=staged.impact_id, task_id=TASK_ID)

    impact = await repository.get_impact(impact_id=staged.impact_id)
    assert stored is True
    assert before is not None
    assert before.task_id is None
    assert impact == replace(before, task_id=TASK_ID)


async def test_task_of_a_calculation_is_not_stored_on_an_impact_that_is_gone_or_no_longer_running(
    db: InfrahubDatabase, empty_database: None
) -> None:
    replaced = await _stage(db=db)
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=_operations())
    repository = build_schema_change_impact_repository(db=db)
    before = await read_schema_change_records(db=db)

    stored_on_replaced = await repository.set_impact_task_id(impact_id=replaced.impact_id, task_id=TASK_ID)
    stored_on_done = await repository.set_impact_task_id(impact_id=staged.impact_id, task_id=TASK_ID)

    assert (stored_on_replaced, stored_on_done) == (False, False)
    assert replaced.impact_id not in before
    assert staged.impact_id in before
    assert await read_schema_change_records(db=db) == before


async def test_an_impact_that_is_no_longer_running_is_not_completed_or_failed_again(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=_operations())
    repository = build_schema_change_impact_repository(db=db)
    before = await read_schema_change_records(db=db)

    completed = await repository.complete_impact(
        impact_id=staged.impact_id, built=_built(staged), facts=_facts(), invalid_operations=(), schema_error=None
    )
    failed = await repository.fail_impact(impact_id=staged.impact_id, error=CALCULATION_ERROR)

    assert (completed, failed) == (False, False)
    assert len(before) == NBR_RECORDS_OF_A_COMPLETED_STAGED_CHANGE
    assert await read_schema_change_records(db=db) == before


@pytest.mark.neo4j
async def test_failure_that_waits_for_a_completion_of_the_same_impact_writes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as completing_db:
            completed = await build_schema_change_impact_repository(db=completing_db).complete_impact(
                impact_id=staged.impact_id,
                built=_built(staged),
                facts=_facts(),
                invalid_operations=(),
                schema_error=None,
            )
            waiting = asyncio.create_task(
                build_schema_change_impact_repository(db=waiting_db).fail_impact(
                    impact_id=staged.impact_id, error=CALCULATION_ERROR
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        failed = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    impact = await build_schema_change_impact_repository(db=db).get_impact(impact_id=staged.impact_id)
    assert (completed, failed) == (True, False)
    assert impact is not None
    assert (impact.status, impact.error) == (SchemaChangeImpactStatus.DONE, None)


@pytest.mark.neo4j
async def test_completion_that_waits_for_a_failure_of_the_same_impact_writes_nothing(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as failing_db:
            failed = await build_schema_change_impact_repository(db=failing_db).fail_impact(
                impact_id=staged.impact_id, error=CALCULATION_ERROR
            )
            waiting = asyncio.create_task(
                build_schema_change_impact_repository(db=waiting_db).complete_impact(
                    impact_id=staged.impact_id,
                    built=_built(staged),
                    facts=_facts(),
                    invalid_operations=(),
                    schema_error=None,
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        completed = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    records = await read_schema_change_records(db=db)
    assert (failed, completed) == (True, False)
    assert records[staged.impact_id].properties["status"] == "failed"
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


@pytest.mark.neo4j
async def test_replacement_that_waits_for_the_completion_of_the_impact_deletes_its_step_and_records(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as completing_db:
            completed = await build_schema_change_impact_repository(db=completing_db).complete_impact(
                impact_id=staged.impact_id,
                built=_built(staged),
                facts=_facts(),
                invalid_operations=(),
                schema_error=None,
            )
            waiting = asyncio.create_task(
                build_schema_change_impact_repository(db=waiting_db).replace_staged_impact_for_recalculation(
                    branch=BRANCH_NAME,
                    schema_change_id=staged.schema_change_id,
                    at=Timestamp(),
                    user_id=RECALCULATING_USER_ID,
                )
            )
            await wait_for_a_blocked_transaction(db=db)
        new_impact_id = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    records = await read_schema_change_records(db=db)
    assert completed is True
    assert new_impact_id is not None
    assert sorted(records) == sorted(
        [
            staged.schema_change_id,
            new_impact_id,
            *records[staged.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
        ]
    )
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


@pytest.mark.neo4j
async def test_staging_again_that_waits_for_the_completion_of_the_impact_deletes_its_step_and_records(
    db: InfrahubDatabase, empty_database: None
) -> None:
    staged = await _stage(db=db)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as completing_db:
            completed = await build_schema_change_impact_repository(db=completing_db).complete_impact(
                impact_id=staged.impact_id,
                built=_built(staged),
                facts=_facts(),
                invalid_operations=(),
                schema_error=None,
            )
            waiting = asyncio.create_task(_stage(db=waiting_db))
            await wait_for_a_blocked_transaction(db=db)
        staged_again = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    records = await read_schema_change_records(db=db)
    assert completed is True
    assert sorted(records) == sorted(
        [
            staged_again.schema_change_id,
            staged_again.impact_id,
            *records[staged_again.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
        ]
    )
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


@dataclass(frozen=True)
class WaitingWriteCase:
    name: str
    write: Callable[[SchemaChangeImpactRepository, StagedSchemaChange], Coroutine[Any, Any, bool]]
    """The write of the impact of the first staged schema change that waits behind the second staging."""


WAITING_WRITE_CASES: list[WaitingWriteCase] = [
    WaitingWriteCase(
        name="completion",
        write=lambda repository, staged: repository.complete_impact(
            impact_id=staged.impact_id, built=_built(staged), facts=_facts(), invalid_operations=(), schema_error=None
        ),
    ),
    WaitingWriteCase(
        name="failure",
        write=lambda repository, staged: repository.fail_impact(impact_id=staged.impact_id, error=CALCULATION_ERROR),
    ),
]


@pytest.mark.neo4j
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in WAITING_WRITE_CASES])
async def test_write_of_an_impact_that_waits_for_a_staging_that_deletes_the_impact_writes_nothing(
    db: InfrahubDatabase, empty_database: None, test_case: WaitingWriteCase
) -> None:
    staged = await _stage(db=db)

    async with db.start_session() as holding_db, db.start_session() as waiting_db:
        async with holding_db.start_transaction() as staging_db:
            staged_again = await _stage(db=staging_db)
            waiting = asyncio.create_task(test_case.write(build_schema_change_impact_repository(db=waiting_db), staged))
            await wait_for_a_blocked_transaction(db=db)
        written = await asyncio.wait_for(waiting, timeout=WAITING_WRITE_DEADLINE_SECONDS)

    records = await read_schema_change_records(db=db)
    assert written is False
    assert sorted(records) == sorted(
        [
            staged_again.schema_change_id,
            staged_again.impact_id,
            *records[staged_again.schema_change_id].peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_OPERATION.value),
        ]
    )
    assert records[staged_again.impact_id].properties["status"] == SchemaChangeImpactStatus.WAITING.value
    assert len(records) == len(["schema change", "impact"]) + BUILT_IMPACT_NBR_OPERATIONS


@dataclass(frozen=True)
class RefusedCompletionCase:
    name: str
    nbr_steps: int | None
    """How many steps the built impact holds; none for a completion without a built impact."""

    error: str
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None


EITHER_STEPS_OR_A_PROBLEM = (
    r"^The completion of an impact takes either its steps or what makes the staged schema change invalid$"
)

REFUSED_COMPLETION_CASES = [
    RefusedCompletionCase(
        name="steps_with_invalid_operations",
        nbr_steps=1,
        invalid_operations=INVALID_OPERATIONS,
        error=EITHER_STEPS_OR_A_PROBLEM,
    ),
    RefusedCompletionCase(
        name="steps_with_a_schema_error", nbr_steps=1, schema_error=SCHEMA_ERROR, error=EITHER_STEPS_OR_A_PROBLEM
    ),
    RefusedCompletionCase(name="no_step_and_no_problem", nbr_steps=None, error=EITHER_STEPS_OR_A_PROBLEM),
    RefusedCompletionCase(
        name="a_schema_error_with_invalid_operations",
        nbr_steps=None,
        invalid_operations=INVALID_OPERATIONS,
        schema_error=SCHEMA_ERROR,
        error=r"^The completion of an impact takes a schema error only when no operation is invalid$",
    ),
    RefusedCompletionCase(
        name="a_built_impact_without_a_step",
        nbr_steps=0,
        error=r"^The impact of a staged schema change holds one step, and 0 were given$",
    ),
    RefusedCompletionCase(
        name="a_built_impact_with_two_steps",
        nbr_steps=2,
        error=r"^The impact of a staged schema change holds one step, and 2 were given$",
    ),
]


class TestRefusedCompletion:
    """Asks for completions that are refused before any write, on one running impact."""

    @pytest.fixture(scope="class")
    async def staged(self, db: InfrahubDatabase, empty_database_scope_class: None) -> StagedSchemaChange:
        return await _stage(db=db)

    @pytest.mark.parametrize("case", REFUSED_COMPLETION_CASES, ids=lambda case: case.name)
    async def test_completion_refuses_what_no_calculation_produces(
        self, db: InfrahubDatabase, staged: StagedSchemaChange, case: RefusedCompletionCase
    ) -> None:
        repository = build_schema_change_impact_repository(db=db)
        before = await read_schema_change_records(db=db)
        built = _built(staged)

        with pytest.raises(ValueError, match=case.error):
            await repository.complete_impact(
                impact_id=staged.impact_id,
                built=replace(built, steps=built.steps * case.nbr_steps) if case.nbr_steps is not None else None,
                facts=_facts(),
                invalid_operations=case.invalid_operations,
                schema_error=case.schema_error,
            )

        assert await read_schema_change_records(db=db) == before
