from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest
from neo4j.exceptions import ConnectionAcquisitionTimeoutError, ServiceUnavailable
from redis.exceptions import ConnectionError as RedisConnectionError

from infrahub.core.diff.update_requester import BranchDiffUpdateRequester
from infrahub.core.schema_change.before_merge.runner import BeforeMergeCalculationRunner
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus, SchemaChangeValidationResult
from infrahub.core.timestamp import Timestamp
from tests.adapters.lock import RecordingLockRegistry
from tests.unit.core.merge.helpers import SERIAL_UNIQUE_PATH, RecordingDiffLocker, build_merge_plan, errored_outcome
from tests.unit.core.schema_change.staging.helpers import AcquireFailingLockRegistry

from .helpers import DIFF_TO_TIME, CalculationRecorder, RecordingNodeIdReader, build_reading, waiting_calculation

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.lock import InfrahubLockRegistry

REQUESTED_AT = Timestamp("2026-03-02T09:10:00Z")
DIFF_UPDATE_STARTED_AT = Timestamp("2026-03-02T09:10:30Z")
LOCK_TTL_SECONDS = 7
START = ["acquire schema-change-before-merge-result.feature", "get feature"]
RELEASE = "release schema-change-before-merge-result.feature"
DIFF_RELEASE = "release diff-update.main__feature"
DIFF_UPDATE = "update feature on main"
STAGES = [
    "impact: Updating the diff of the branch",
    "refresh main",
    "refresh feature",
    DIFF_UPDATE,
    "impact: Reading the branch and its schema",
    "acquire diff-update.main__feature",
    "read feature on main",
    "read node IDs",
    DIFF_RELEASE,
    "impact: Running the validations",
    "validate steps",
    "validate data",
    "impact: Counting the migrations",
    "count",
    "impact: Storing the impact",
    "build",
    "complete",
]


@pytest.fixture
def recorder(equivalence_base_schema: SchemaBranch) -> CalculationRecorder:
    return CalculationRecorder(
        record=waiting_calculation(at=REQUESTED_AT),
        reading=build_reading(plan=build_merge_plan(base_schema=equivalence_base_schema)),
    )


async def run_calculation(*, recorder: CalculationRecorder, lock_registry: InfrahubLockRegistry | None = None) -> None:
    registry = lock_registry or RecordingLockRegistry(timeline=recorder.timeline)
    lock = registry.get(name="feature", namespace="schema-change-before-merge-result", ttl=LOCK_TTL_SECONDS, renew=True)
    runner = BeforeMergeCalculationRunner(
        repository=recorder,
        lock_registry=registry,
        lock_ttl_seconds=LOCK_TTL_SECONDS,
        current_schemas=recorder,
        diff_update_requester=BranchDiffUpdateRequester(diff_coordinator=recorder),
        diff_locker=RecordingDiffLocker(lock_registry=registry),
        source_branch=recorder.reading.branch,
        destination_branch=recorder.reading.default_branch,
        reader=recorder,
        node_id_reader=RecordingNodeIdReader(recorder=recorder),
        step_validator=recorder,
        migration_counter=recorder,
        record_builder=recorder,
        clock=lambda: DIFF_UPDATE_STARTED_AT,
    )
    await runner.run(branch_name="feature", impact_id="impact")
    assert not await lock.locked()


async def test_holds_the_diff_lock_only_for_the_read_and_the_calculation_lock_through_completion(
    recorder: CalculationRecorder,
) -> None:
    await run_calculation(recorder=recorder)
    assert recorder.calls == [*START, *STAGES, RELEASE]
    ((impact_id, records),) = recorder.completed
    assert (impact_id, records.impact.calculated_by) == ("impact", "requester")


async def test_branches_are_read_at_the_end_time_of_the_diff(recorder: CalculationRecorder) -> None:
    await run_calculation(recorder=recorder)

    assert recorder.read_at == [DIFF_TO_TIME]


@dataclass(frozen=True)
class EarlierDiff:
    name: str
    diff_to_times: list[Timestamp]
    read_at: Timestamp


EARLIER_DIFFS = [
    EarlierDiff(
        name="second_diff_ends_after_the_update_started",
        diff_to_times=[Timestamp("2026-03-02T09:10:20Z"), DIFF_TO_TIME],
        read_at=DIFF_TO_TIME,
    ),
    EarlierDiff(
        name="second_diff_ends_before_the_update_started_too",
        diff_to_times=[Timestamp("2026-03-02T09:10:20Z"), Timestamp("2026-03-02T09:10:25Z"), DIFF_TO_TIME],
        read_at=Timestamp("2026-03-02T09:10:25Z"),
    ),
]


@pytest.mark.parametrize("case", EARLIER_DIFFS, ids=[case.name for case in EARLIER_DIFFS])
async def test_diff_that_ends_before_its_update_started_is_updated_once_more(
    recorder: CalculationRecorder, case: EarlierDiff
) -> None:
    recorder.diff_to_times = case.diff_to_times

    await run_calculation(recorder=recorder)

    update = STAGES.index(DIFF_UPDATE)
    assert recorder.calls == [*START, *STAGES[:update], DIFF_UPDATE, *STAGES[update:], RELEASE]
    assert recorder.read_at == [case.read_at]


async def test_checker_error_completes_the_calculation_without_storing_the_raw_error(
    recorder: CalculationRecorder,
) -> None:
    recorder.constraint_result.validations = (
        errored_outcome(constraint_name="attribute.unique.update", path=SERIAL_UNIQUE_PATH),
    )

    await run_calculation(recorder=recorder)

    assert recorder.calls == [*START, *STAGES, RELEASE]
    ((impact_id, records),) = recorder.completed
    assert (impact_id, records.impact.status) == ("impact", SchemaChangeImpactStatus.DONE)
    (validation,) = records.data_validations
    assert (validation.result, validation.error) == (SchemaChangeValidationResult.ERROR, None)


@pytest.mark.parametrize(
    "stage",
    [
        "Updating the diff of the branch",
        "Reading the branch and its schema",
        "Running the validations",
        "Counting the migrations",
        "Storing the impact",
    ],
)
async def test_stops_at_the_first_stage_that_finds_its_result_replaced(
    recorder: CalculationRecorder, stage: str
) -> None:
    recorder.replace_at = stage
    await run_calculation(recorder=recorder)
    assert recorder.calls == [*START, *STAGES[: STAGES.index(f"impact: {stage}") + 1], RELEASE]


@pytest.mark.parametrize("change", ["failed", "replaced", "deleted"])
async def test_only_the_requested_waiting_record_can_be_processed(recorder: CalculationRecorder, change: str) -> None:
    assert recorder.record is not None
    if change == "failed":
        recorder.record = replace(recorder.record, status=SchemaChangeImpactStatus.FAILED, error="Failed")
    elif change == "replaced":
        recorder.record = replace(recorder.record, uuid="later")
    else:
        recorder.record = None
    await run_calculation(recorder=recorder)
    assert recorder.calls == [*START, RELEASE]


@pytest.mark.parametrize("error_type", [ConnectionAcquisitionTimeoutError, ServiceUnavailable])
async def test_a_connection_error_reading_the_reserved_result_fails_the_calculation(
    recorder: CalculationRecorder, error_type: type[Exception]
) -> None:
    recorder.get_error = error_type("Internal connection details")

    await run_calculation(recorder=recorder)

    assert recorder.calls == [*START, "fail", RELEASE]
    assert recorder.errors == [
        (
            "impact",
            "The calculation failed while reading the branch and its schema. The log of its task holds the details.",
        )
    ]


@dataclass(frozen=True)
class StageFailure:
    name: str
    call: str
    action: str


STAGE_FAILURES: list[StageFailure] = [
    StageFailure(name="refresh", call="refresh feature", action="updating the diff of the branch"),
    StageFailure(name="update", call="update feature on main", action="updating the diff of the branch"),
    StageFailure(name="read", call="read feature on main", action="reading the branch and its schema"),
    StageFailure(name="node_ids", call="read node IDs", action="reading the branch and its schema"),
    StageFailure(name="validate_steps", call="validate steps", action="running the validations"),
    StageFailure(name="validate_data", call="validate data", action="running the validations"),
    StageFailure(name="count", call="count", action="counting the migrations"),
    StageFailure(name="build", call="build", action="storing the impact"),
    StageFailure(name="complete", call="complete", action="storing the impact"),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STAGE_FAILURES])
async def test_a_stage_exception_stores_only_the_public_error_and_frees_the_locks(
    recorder: CalculationRecorder, case: StageFailure, caplog: pytest.LogCaptureFixture
) -> None:
    recorder.raise_at = case.call
    with caplog.at_level(logging.ERROR, logger="infrahub.tasks"):
        await run_calculation(recorder=recorder)
    (log,) = caplog.records
    assert log.getMessage() == "Pre-merge calculation impact on branch feature failed"
    assert isinstance(log.exc_info, tuple)
    assert str(log.exc_info[1]) == (
        "Internal checker details"
        if case.name in {"validate_steps", "validate_data"}
        else "Internal calculation details"
    )
    reached = STAGES[: STAGES.index(case.call) + 1]
    if case.name in {"read", "node_ids"}:
        reached.append(DIFF_RELEASE)
    assert recorder.calls == [*START, *reached, "fail", RELEASE]
    assert recorder.errors == [
        ("impact", f"The calculation failed while {case.action}. The log of its task holds the details.")
    ]


async def test_lock_failure_stores_the_public_error_without_starting_the_diff(recorder: CalculationRecorder) -> None:
    registry = AcquireFailingLockRegistry(error=RedisConnectionError("Internal Redis details"))
    await run_calculation(recorder=recorder, lock_registry=registry)
    assert recorder.calls == ["fail"]
    assert recorder.errors == [
        ("impact", "The calculation failed while taking the lock of the branch. The log of its task holds the details.")
    ]


async def test_a_retried_task_cannot_restart_a_stopped_calculation(recorder: CalculationRecorder) -> None:
    assert recorder.record is not None
    recorder.record = replace(recorder.record, status=SchemaChangeImpactStatus.RUNNING, stage="Running the validations")
    await run_calculation(recorder=recorder)
    assert recorder.calls == [*START, RELEASE]
