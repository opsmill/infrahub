from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.before_merge.models import BeforeMergeMigrationCounts, BeforeMergeStepValidation
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.enums import (
    SchemaChangeImpactStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.factory import (
    build_before_merge_result_repository,
    build_schema_change_history_reader,
    build_schema_change_repository,
)
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.before_merge.helpers import result_with_data_validation
from tests.component.core.schema_change.helpers import (
    BUILT_IMPACT_NBR_OPERATIONS,
    STAGING_USER_ID,
    WAITING_WRITE_DEADLINE_SECONDS,
    build_built_impact,
    build_direct_planned_step,
    store_applied_schema_change,
    wait_for_a_blocked_transaction,
)
from tests.helpers.schema_change import build_seeded_operations, read_schema_change_records

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecords
    from infrahub.core.schema_change.before_merge.repository import BeforeMergeResultRepository
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "check-merge"
TASK_ID = "calculation-task"
ERROR = "The validations could not run."


async def _start(repository: BeforeMergeResultRepository) -> str:
    current = await repository.get(branch=BRANCH_NAME)
    impact_id = await repository.start(
        branch=BRANCH_NAME,
        at=Timestamp(),
        user_id=STAGING_USER_ID,
        expected_impact_id=current.uuid if current else None,
    )
    assert impact_id is not None
    return impact_id


async def _assert_writes_refused(
    *, repository: BeforeMergeResultRepository, impact_id: str, records: BeforeMergeRecords
) -> None:
    assert not await repository.set_task(impact_id=impact_id, task_id="other-task")
    assert not await repository.set_stage(impact_id=impact_id, stage="Reading")
    assert not await repository.complete(impact_id=impact_id, records=records)
    assert not await repository.fail(impact_id=impact_id, error="Other error")


class TestBeforeMergeResultRepository:
    @pytest.fixture(scope="class")
    async def branch(self, db: InfrahubDatabase, car_person_schema_scope_class: SchemaBranch) -> Branch:
        return await create_branch(db=db, branch_name=BRANCH_NAME)

    @pytest.fixture(scope="class")
    async def staged(self, db: InfrahubDatabase, branch: Branch) -> StagedSchemaChange:
        staged = await build_schema_change_repository(db=db).stage_schema_change(
            branch=branch.name,
            operations=build_seeded_operations(nbr_operations=1),
            at=Timestamp(),
            user_id=STAGING_USER_ID,
        )
        assert staged is not None
        return staged

    @pytest.fixture(scope="class")
    def repository(self, db: InfrahubDatabase) -> BeforeMergeResultRepository:
        return build_before_merge_result_repository(db=db)

    @pytest.fixture(scope="class")
    async def records(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        default_branch_scope_class: Branch,
        car_person_schema_scope_class: SchemaBranch,
        staged: StagedSchemaChange,
    ) -> BeforeMergeRecords:
        changes = build_schema_change_repository(db=db)
        operations = build_seeded_operations(nbr_operations=BUILT_IMPACT_NBR_OPERATIONS)
        main = await store_applied_schema_change(
            repository=changes, branch=default_branch_scope_class.name, operations=operations, version=1
        )
        feature = await store_applied_schema_change(
            repository=changes, branch=branch.name, operations=operations, version=1
        )
        first = build_direct_planned_step(schema_change_id=main.schema_change_id, operations=operations)
        (second,) = build_built_impact(
            schema_change_id=feature.schema_change_id, operations=operations, failing_node_ids=["missing-color"]
        ).steps
        steps = (
            BeforeMergeStepValidation(
                step=replace(first, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                status=SchemaChangeStepStatus.PASSES,
                validations=(),
                target_version=None,
            ),
            BeforeMergeStepValidation(
                step=replace(second.step, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                status=second.status,
                validations=second.validations,
                target_version=2,
            ),
        )
        result = result_with_data_validation(branch=branch, schema=car_person_schema_scope_class)
        result = replace(
            result,
            reading=replace(
                result.reading,
                facts=replace(result.reading.facts, staged_schema_change_id=staged.schema_change_id),
                refusals=("A schema change is staged.",),
            ),
            validation=replace(result.validation, steps=steps),
            counts=BeforeMergeMigrationCounts(by_step=((second.migrations[0],), second.migrations)),
        )
        return BeforeMergeRecordBuilder().build(result=result, user_id=STAGING_USER_ID)

    async def test_get_ignores_staged_impact_and_its_writes_are_refused(
        self,
        db: InfrahubDatabase,
        repository: BeforeMergeResultRepository,
        staged: StagedSchemaChange,
        records: BeforeMergeRecords,
    ) -> None:
        before = await read_schema_change_records(db=db)
        assert before[staged.impact_id].properties["status"] == "waiting"
        assert await repository.get(branch=BRANCH_NAME) is None
        await _assert_writes_refused(repository=repository, impact_id=staged.impact_id, records=records)
        assert await read_schema_change_records(db=db) == before

    @pytest.mark.neo4j
    async def test_concurrent_first_starts_reserve_only_the_first_calculation(
        self,
        db: InfrahubDatabase,
        repository: BeforeMergeResultRepository,
        staged: StagedSchemaChange,
    ) -> None:
        async with db.start_session() as holding, db.start_session() as waiting:
            async with holding.start_transaction() as transaction:
                first = await build_before_merge_result_repository(db=transaction).start(
                    branch=BRANCH_NAME, at=Timestamp(), user_id=STAGING_USER_ID, expected_impact_id=None
                )
                pending = asyncio.create_task(
                    build_before_merge_result_repository(db=waiting).start(
                        branch=BRANCH_NAME, at=Timestamp(), user_id=STAGING_USER_ID, expected_impact_id=None
                    )
                )
                await wait_for_a_blocked_transaction(db=db)
            second = await asyncio.wait_for(pending, timeout=WAITING_WRITE_DEADLINE_SECONDS)
        impact = await repository.get(branch=BRANCH_NAME)
        assert impact is not None
        assert first is not None
        assert impact.uuid == first
        assert second is None
        stored = await read_schema_change_records(db=db)
        assert {key for key, value in stored.items() if value.label == "SchemaChangeImpact"} == {
            staged.impact_id,
            first,
        }

    async def test_five_starts_keep_one_waiting_impact(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, staged: StagedSchemaChange
    ) -> None:
        at = Timestamp()
        current = await repository.get(branch=BRANCH_NAME)
        previous_id = current.uuid if current else None
        ids = []
        for _ in range(5):
            previous_id = await repository.start(
                branch=BRANCH_NAME, at=at, user_id=STAGING_USER_ID, expected_impact_id=previous_id
            )
            assert previous_id is not None
            ids.append(previous_id)
        assert len(set(ids)) == 5
        stored = await read_schema_change_records(db=db)
        assert {key for key, value in stored.items() if value.label == "SchemaChangeImpact"} == {
            staged.impact_id,
            ids[-1],
        }
        impact = await repository.get(branch=BRANCH_NAME)
        assert impact is not None
        assert (impact.uuid, impact.calculated_at, impact.calculated_by) == (ids[-1], at.to_string(), STAGING_USER_ID)
        assert (impact.status, impact.stage) == (SchemaChangeImpactStatus.WAITING, None)
        assert await repository.get(branch="main") is None

    async def test_complete_stores_the_calculation_of_an_impact_that_is_still_waiting(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        impact_id = await _start(repository)

        assert await repository.complete(impact_id=impact_id, records=records)

        assert await repository.get(branch=BRANCH_NAME) == replace(records.impact, uuid=impact_id)
        await _assert_children(db=db, impact_id=impact_id, records=records)

    async def test_complete_keeps_request_id_and_task_and_stores_the_calculation(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        impact_id = await _start(repository)
        assert await repository.set_task(impact_id=impact_id, task_id=TASK_ID)
        assert await repository.set_stage(impact_id=impact_id, stage="Running the validations")
        running = await repository.get(branch=BRANCH_NAME)
        assert running is not None
        assert (running.task_id, running.stage) == (TASK_ID, "Running the validations")

        assert await repository.complete(impact_id=impact_id, records=records)
        await _assert_writes_refused(repository=repository, impact_id=impact_id, records=records)
        assert await repository.get(branch=BRANCH_NAME) == replace(records.impact, uuid=impact_id, task_id=TASK_ID)
        await _assert_children(db=db, impact_id=impact_id, records=records)

    async def test_start_removes_the_entire_result(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        await repository.store_done(branch=BRANCH_NAME, records=records)
        await _assert_children(db=db, impact_id=records.impact.uuid, records=records)

        new_id = await _start(repository)

        stored = await read_schema_change_records(db=db)
        previous = {
            records.impact.uuid,
            *(item.step.uuid for item in records.steps),
            *(item.migration.uuid for step in records.steps for item in step.migrations),
            *(item.validation.uuid for step in records.steps for item in step.validations),
            *(item.uuid for item in records.data_validations),
        }
        assert previous.isdisjoint(stored)
        assert stored[new_id].edges == ()

    async def test_store_done_replaces_the_running_calculation(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        old_id = await _start(repository)
        await repository.store_done(branch=BRANCH_NAME, records=records)
        assert (
            await repository.start(
                branch=BRANCH_NAME, at=Timestamp(), user_id=STAGING_USER_ID, expected_impact_id=old_id
            )
            is None
        )
        await _assert_writes_refused(repository=repository, impact_id=old_id, records=records)
        assert await repository.get(branch=BRANCH_NAME) == records.impact
        await _assert_children(db=db, impact_id=records.impact.uuid, records=records)

    async def test_missing_source_schema_change_prevents_a_partial_result(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        impact_id = await _start(repository)
        first, second = records.steps
        missing = replace(second, step=replace(second.step, source_schema_change_id="missing"))
        incomplete = replace(records, steps=(first, missing))
        before = await read_schema_change_records(db=db)

        assert not await repository.complete(impact_id=impact_id, records=incomplete)
        with pytest.raises(ValueError, match="The branch or a schema change of the pre-merge result is missing"):
            await repository.store_done(branch=BRANCH_NAME, records=incomplete)
        assert await read_schema_change_records(db=db) == before

    @pytest.mark.neo4j
    async def test_failure_removes_stage_and_prevents_a_waiting_completion(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        impact_id = await _start(repository)
        async with db.start_session() as holding, db.start_session() as waiting:
            async with holding.start_transaction() as transaction:
                assert await build_before_merge_result_repository(db=transaction).fail(impact_id=impact_id, error=ERROR)
                pending = asyncio.create_task(
                    build_before_merge_result_repository(db=waiting).complete(impact_id=impact_id, records=records)
                )
                await wait_for_a_blocked_transaction(db=db)
            assert not await asyncio.wait_for(pending, timeout=WAITING_WRITE_DEADLINE_SECONDS)

        await _assert_writes_refused(repository=repository, impact_id=impact_id, records=records)
        impact = await repository.get(branch=BRANCH_NAME)
        assert impact is not None
        assert (impact.status, impact.stage, impact.error) == (SchemaChangeImpactStatus.FAILED, None, ERROR)
        assert (await read_schema_change_records(db=db))[impact_id].edges == ()

    @pytest.mark.neo4j
    async def test_merge_prevents_reservation_and_deletion_prevents_completion(
        self, db: InfrahubDatabase, repository: BeforeMergeResultRepository, records: BeforeMergeRecords
    ) -> None:
        branch = await create_branch(db=db, branch_name="deleting-calculation")
        impact_id = await repository.start(
            branch=branch.name, at=Timestamp(), user_id=STAGING_USER_ID, expected_impact_id=None
        )
        assert impact_id is not None
        before = await read_schema_change_records(db=db)
        assert before[impact_id].edges == ()

        for status in (BranchStatus.MERGING, BranchStatus.MERGE_FAILED, BranchStatus.MERGED):
            branch.status = status
            await branch.save(db=db)
            assert (
                await repository.start(
                    branch=branch.name, at=Timestamp(), user_id=STAGING_USER_ID, expected_impact_id=impact_id
                )
                is None
            )
        assert await read_schema_change_records(db=db) == before

        completing = replace(records, impact=replace(records.impact, branch=branch.name))
        async with db.start_session() as holding, db.start_session() as waiting:
            async with holding.start_transaction() as transaction:
                branch.status = BranchStatus.DELETING
                await branch.save(db=transaction)
                pending = asyncio.create_task(
                    build_before_merge_result_repository(db=waiting).complete(impact_id=impact_id, records=completing)
                )
                await wait_for_a_blocked_transaction(db=db)
            assert not await asyncio.wait_for(pending, timeout=WAITING_WRITE_DEADLINE_SECONDS)
        assert await read_schema_change_records(db=db) == before


async def _assert_children(*, db: InfrahubDatabase, impact_id: str, records: BeforeMergeRecords) -> None:
    reader = build_schema_change_history_reader(db=db)
    pages = await reader.list_impact_steps(impact_ids=[impact_id], limit=2, offset=0)
    steps = pages[impact_id].steps
    assert steps == [item.step for item in records.steps]
    assert [(step.position, step.target_version) for step in steps] == [(0, None), (1, 2)]
    step_ids = [step.uuid for step in steps]
    sources = await reader.list_step_schema_changes(step_ids=step_ids)
    assert [sources[step.uuid].uuid for step in steps] == [step.source_schema_change_id for step in steps]
    migrations = await reader.list_migrations(step_ids=step_ids, limit=2, offset=0)
    validations = await reader.list_validations(step_ids=step_ids, limit=2, offset=0)
    for item in records.steps:
        assert migrations[item.step.uuid].migrations == list(item.migrations)
        assert [(row.validation.uuid, row.causes) for row in validations[item.step.uuid].validations] == [
            (row.validation.uuid, row.causes) for row in item.validations
        ]
    stored = await read_schema_change_records(db=db)
    (data,) = records.data_validations
    assert stored[impact_id].peers("SCHEMA_IMPACT_HAS_VALIDATION") == [data.uuid]
    assert stored[data.uuid].properties["failing_node_ids"] == ["node-0"]
    assert [
        key for key, value in stored.items() if data.uuid in value.peers("SCHEMA_OPERATION_CAUSED_VALIDATION")
    ] == []
