from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.schema import SchemaRoot, SchemaWarning, SchemaWarningType
from infrahub.core.schema.cleared_fields import SchemaFieldClears
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.impact_repository import build_waiting_staged_impact
from infrahub.core.schema_change.repository import StagedSchemaChange, StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
from infrahub.core.schema_change.staging.stager import SchemaChangeStager, SchemaStageResult, StagingCandidate
from infrahub.core.timestamp import Timestamp
from infrahub.events.schema_change_action import SchemaChangeStagedEvent
from infrahub.exceptions import (
    SchemaChangeWithoutOperationError,
    SchemaNotValidError,
    StagedImpactNotSubmittedError,
    StagedSchemaChangeApplyUnfinishedError,
    UnsubmittedImpactState,
)
from infrahub.lock import InfrahubLockRegistry
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from tests.adapters.event import FailingInfrahubEvent, HeldInfrahubEvent, MemoryInfrahubEvent
from tests.adapters.lock import LockTimeline, RecordingLockRegistry
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import base_node_definition, build_base_schema_root
from tests.unit.core.schema_change.staging.helpers import (
    BRANCH_NAME,
    HELD_CALL_WAIT_SECONDS,
    READ_CANDIDATE,
    READ_STAGING_BRANCH,
    SCHEMA_CHANGE_ID,
    SEND_EVENT,
    STAGED_AT,
    STORE_STAGED_CHANGE,
    SUBMIT_CALCULATION,
    USER_ID,
    CandidateReadCall,
    CheckpointingEventService,
    CheckpointingStagedSchemaChangeWriter,
    CheckpointingStagingCandidateReader,
    CheckpointingWorkflow,
    FixedApplyStateReader,
    FixedStagedSchemaChangeReader,
    FixedStagingCandidateReader,
    HeldStagedSchemaChangeWriter,
    ImpactFailure,
    ImpactStoreErrors,
    RecordingImpactStore,
    RecordingStagedSchemaChangeWriter,
    SequencedStagedSchemaChangeReader,
    build_staged,
)

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.models import SchemaChangeImpact

REQUEST_ID = "7c1e5a90-4b2d-4f38-a6e1-0d9b3c5f7a24"
IMPACT_ID = "18a2cd60-3333-4a6b-9c3d-2e4f6a8b0c1d"
STAGED = StagedSchemaChange(schema_change_id=SCHEMA_CHANGE_ID, impact_id=IMPACT_ID)
NOT_STARTED_ERROR = "The calculation could not be started."
TASK_SERVER_ERROR = "The task server did not answer"
DATABASE_ERROR = "Unable to connect to the database at bolt://database:7687"
LEFT_WAITING_ERROR = (
    f"Could not submit the impact calculation of the schema change staged on the branch '{BRANCH_NAME}'. The impact "
    "still shows as waiting, although no calculation was submitted for it. Recalculate the impact to replace it."
)
NO_OPERATION_ERROR = (
    f"The schema files change the schema of the branch {BRANCH_NAME}, but their changes gave no operation, so "
    "nothing was staged. This is an error in Infrahub, not in the schema files: please report it."
)
APPLY_STARTED_AT = Timestamp("2026-03-03T09:58:00.000000Z")
APPLY_RUNNING_ERROR = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. Wait until the apply task ends, then retry."
APPLY_ENDED_ERROR = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' was running when this request ran, and has ended "
    "since. Retry the request."
)
INVALID_FILES_ERROR = "The attribute manufacturer of TestingDevice has an invalid label"
CANDIDATE_WARNING = SchemaWarning(type=SchemaWarningType.KEPT_VALUE, message="The label of manufacturer is kept")
NO_FIELD_CLEARS = SchemaFieldClears()


def relabel_manufacturer() -> SchemaRoot:
    device = base_node_definition(TestKind.DEVICE)
    device.get_attribute(name="manufacturer").label = "Maker"
    return SchemaRoot(nodes=[device])


def build_candidate(schema: SchemaBranch, schema_root: SchemaRoot) -> SchemaCandidate:
    return build_schema_candidate_builder().from_schema_root(
        branch_schema=schema, schema_root=schema_root, default_branch_schema=schema, clears=NO_FIELD_CLEARS
    )


def build_gate_without_apply() -> StagedApplyGate:
    """Build a gate of a branch that holds no staged schema change, so no apply refuses the staging."""
    return StagedApplyGate(
        schema_changes=FixedStagedSchemaChangeReader(staged={}),
        apply_state_reader=FixedApplyStateReader(state=StagedApplyState.NONE),
        clock=Timestamp,
    )


def build_gate_with_apply_from_check(check: int | None) -> StagedApplyGate:
    """Build a gate that finds a running apply from its check of this number on, counted from one, or at no check."""
    staged_with_a_running_apply = build_staged(running_apply_started_at=APPLY_STARTED_AT)
    sequence: list[StagedSchemaChangeState | None] = [None]
    if check is not None:
        sequence = [*[None] * (check - 1), staged_with_a_running_apply]
    return StagedApplyGate(
        schema_changes=SequencedStagedSchemaChangeReader(sequence=sequence),
        apply_state_reader=FixedApplyStateReader(state=StagedApplyState.RUNNING),
        clock=Timestamp,
    )


@dataclass(frozen=True)
class RefusedStagingCase:
    name: str
    apply_found_from_check: int | None
    """The check of the gate, counted from one, from which it finds a running apply; none for no check."""

    candidate_error: Exception | None
    stores: bool
    """Whether the stage statement stores the schema change, or finds a running apply and stores nothing."""

    expected_stagings: int
    expected_error: str


@dataclass
class Staging:
    """A stager of submitted schema files, with the doubles that it reads, writes, sends to and submits to."""

    stager: SchemaChangeStager
    reader: FixedStagingCandidateReader
    writer: RecordingStagedSchemaChangeWriter
    events: MemoryInfrahubEvent
    workflow: ContextRecordingWorkflow
    store: RecordingImpactStore
    impact: SchemaChangeImpact
    context: InfrahubContext

    async def run(self, schemas: list[SchemaRoot]) -> SchemaStageResult:
        return await self.stager.stage(
            branch_name=BRANCH_NAME,
            schemas=schemas,
            clears=NO_FIELD_CLEARS,
            file_clears=[NO_FIELD_CLEARS] * len(schemas),
            account_id=USER_ID,
            context=self.context,
            request_id=REQUEST_ID,
        )

    def staged_events(self) -> list[tuple[str, str, str | None, str]]:
        """Return the branch, the schema change, the account and the request of each staging event that was sent."""
        return [
            (event.branch_name, event.schema_change_id, event.meta.account_id, event.meta.request_id)
            for event in self.events.events
            if isinstance(event, SchemaChangeStagedEvent)
        ]


@dataclass(frozen=True)
class StagingSetup:
    """What a staging finds, and the collaborators that replace the ones that raise nothing."""

    events: MemoryInfrahubEvent | None = None
    store_errors: ImpactStoreErrors | None = None
    refusal: RefusedStagingCase | None = None
    """The apply that refuses the staging; none when no apply refuses it."""

    writer: RecordingStagedSchemaChangeWriter | None = None
    """The writer of the staging; by default it returns `STAGED`, or none when the refusal case stores nothing."""

    is_impact_held: bool = True
    """Whether the impact store holds the impact; it does not when another request replaced it."""


DEFAULT_STAGING_SETUP = StagingSetup()


def build_staging(candidate: SchemaCandidate, setup: StagingSetup = DEFAULT_STAGING_SETUP) -> Staging:
    """Build a staging over the candidate, as the setup describes."""
    refusal = setup.refusal
    branch = Branch(name=BRANCH_NAME)
    impact = replace(
        build_waiting_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID), uuid=IMPACT_ID
    )
    reader = FixedStagingCandidateReader(
        reading=StagingCandidate(branch=branch, candidate=candidate, warnings=[CANDIDATE_WARNING]),
        candidate_error=None if refusal is None else refusal.candidate_error,
    )
    writer = (
        RecordingStagedSchemaChangeWriter(staged=STAGED if refusal is None or refusal.stores else None)
        if setup.writer is None
        else setup.writer
    )
    events = MemoryInfrahubEvent() if setup.events is None else setup.events
    workflow = ContextRecordingWorkflow()
    store = RecordingImpactStore(impact=impact if setup.is_impact_held else None, journal=[], errors=setup.store_errors)
    return Staging(
        stager=SchemaChangeStager(
            lock_registry=InfrahubLockRegistry(local_only=True),
            apply_gate=build_gate_without_apply()
            if refusal is None
            else build_gate_with_apply_from_check(check=refusal.apply_found_from_check),
            candidate_reader=reader,
            schema_changes=writer,
            event_service=events,
            submitter=StagedImpactCalculationSubmitter(workflow=workflow, impacts=store),
        ),
        reader=reader,
        writer=writer,
        events=events,
        workflow=workflow,
        store=store,
        impact=impact,
        context=InfrahubContext.init(
            branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID)
        ),
    )


async def test_stage_of_files_that_change_the_schema_stores_it_sends_its_event_and_submits_its_calculation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(candidate=candidate)
    schemas = [relabel_manufacturer()]

    result = await staging.run(schemas=schemas)

    assert staging.reader.branch_reads == [BRANCH_NAME]
    assert staging.reader.calls == [
        CandidateReadCall(
            branch_name=BRANCH_NAME, schemas=tuple(schemas), clears=NO_FIELD_CLEARS, file_clears=(NO_FIELD_CLEARS,)
        )
    ]
    [staged] = staging.writer.calls
    assert (staged.branch, staged.operations, staged.user_id) == (BRANCH_NAME, tuple(candidate.operations), USER_ID)
    assert len(staged.operations) == 1
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert [(call["workflow"], call["parameters"]) for call in staging.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": BRANCH_NAME, "impact_id": staging.impact.uuid})
    ]
    assert result == SchemaStageResult(
        schema_change_id=SCHEMA_CHANGE_ID,
        task_id=staging.workflow.task_ids[0],
        diff=candidate.validation.diff,
        warnings=[CANDIDATE_WARNING],
    )
    assert staging.store.failures == []


async def test_stage_of_files_that_change_nothing_stages_nothing_and_returns_no_ids(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=build_base_schema_root())
    staging = build_staging(candidate=candidate)

    result = await staging.run(schemas=[build_base_schema_root()])

    assert candidate.validation.diff.all == []
    assert result == SchemaStageResult(
        schema_change_id=None, task_id=None, diff=candidate.validation.diff, warnings=[CANDIDATE_WARNING]
    )
    assert (staging.writer.calls, staging.staged_events(), staging.workflow.submit_calls) == ([], [], [])


async def test_stage_of_changes_that_give_no_operation_is_refused_and_stages_nothing(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(candidate=replace(candidate, operations=[]))

    with pytest.raises(SchemaChangeWithoutOperationError, match=f"^{re.escape(NO_OPERATION_ERROR)}$"):
        await staging.run(schemas=[relabel_manufacturer()])

    assert candidate.validation.diff.all != []
    assert (staging.writer.calls, staging.staged_events(), staging.workflow.submit_calls) == ([], [], [])


REFUSED_STAGING_CASES: list[RefusedStagingCase] = [
    RefusedStagingCase(
        name="apply_running_before_the_global_schema_lock",
        apply_found_from_check=1,
        candidate_error=None,
        stores=True,
        expected_stagings=0,
        expected_error=APPLY_RUNNING_ERROR,
    ),
    RefusedStagingCase(
        name="apply_started_while_the_request_waited_for_the_global_schema_lock",
        apply_found_from_check=2,
        candidate_error=None,
        stores=True,
        expected_stagings=0,
        expected_error=APPLY_RUNNING_ERROR,
    ),
    RefusedStagingCase(
        name="apply_started_while_the_request_waited_for_the_global_schema_lock_with_invalid_files",
        apply_found_from_check=2,
        candidate_error=SchemaNotValidError(message=INVALID_FILES_ERROR),
        stores=True,
        expected_stagings=0,
        expected_error=APPLY_RUNNING_ERROR,
    ),
    RefusedStagingCase(
        name="stage_statement_found_a_running_apply_that_ended_before_the_next_read",
        apply_found_from_check=None,
        candidate_error=None,
        stores=False,
        expected_stagings=1,
        expected_error=APPLY_ENDED_ERROR,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_STAGING_CASES])
async def test_stage_while_an_apply_runs_is_refused_and_stores_sends_and_submits_nothing(
    equivalence_base_schema: SchemaBranch, case: RefusedStagingCase
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(candidate=candidate, setup=StagingSetup(refusal=case))

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(case.expected_error)}$"):
        await staging.run(schemas=[relabel_manufacturer()])

    assert len(staging.writer.calls) == case.expected_stagings
    assert (staging.staged_events(), staging.workflow.submit_calls, staging.store.failures) == ([], [], [])


async def test_stage_whose_submission_raises_returns_the_schema_change_without_a_task_and_has_sent_its_event(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(candidate=candidate)
    staging.workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))

    result = await staging.run(schemas=[relabel_manufacturer()])

    assert result == SchemaStageResult(
        schema_change_id=SCHEMA_CHANGE_ID, task_id=None, diff=candidate.validation.diff, warnings=[CANDIDATE_WARNING]
    )
    assert len(staging.writer.calls) == 1
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert staging.store.failures == [ImpactFailure(impact_id=staging.impact.uuid, error=NOT_STARTED_ERROR)]
    assert staging.workflow.submit_calls == []


async def test_stage_whose_submission_raises_raises_its_error_when_the_impact_cannot_be_set_to_failed(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(
        candidate=candidate, setup=StagingSetup(store_errors=ImpactStoreErrors(failure=ConnectionError(DATABASE_ERROR)))
    )
    staging.workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))

    with pytest.raises(StagedImpactNotSubmittedError, match=rf"^{re.escape(LEFT_WAITING_ERROR)}$") as raised:
        await staging.run(schemas=[relabel_manufacturer()])

    assert raised.value.impact_state is UnsubmittedImpactState.LEFT_WAITING
    assert str(raised.value.__cause__) == TASK_SERVER_ERROR
    assert len(staging.writer.calls) == 1
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert staging.store.failures == []
    assert staging.workflow.submit_calls == []


async def test_stage_whose_submission_raises_returns_the_schema_change_without_a_task_when_the_impact_was_replaced(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(candidate=candidate, setup=StagingSetup(is_impact_held=False))
    staging.workflow.failures.append(RuntimeError(TASK_SERVER_ERROR))

    result = await staging.run(schemas=[relabel_manufacturer()])

    assert result == SchemaStageResult(
        schema_change_id=SCHEMA_CHANGE_ID, task_id=None, diff=candidate.validation.diff, warnings=[CANDIDATE_WARNING]
    )
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert staging.store.failures == []
    assert staging.workflow.submit_calls == []


async def test_stage_whose_event_cannot_be_sent_still_submits_its_calculation(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    staging = build_staging(
        candidate=candidate, setup=StagingSetup(events=FailingInfrahubEvent(failing_kind=SchemaChangeStagedEvent))
    )

    result = await staging.run(schemas=[relabel_manufacturer()])

    assert result == SchemaStageResult(
        schema_change_id=SCHEMA_CHANGE_ID,
        task_id=staging.workflow.task_ids[0],
        diff=candidate.validation.diff,
        warnings=[CANDIDATE_WARNING],
    )
    assert len(staging.writer.calls) == 1
    assert staging.staged_events() == []
    assert [(call["workflow"], call["parameters"]) for call in staging.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": BRANCH_NAME, "impact_id": staging.impact.uuid})
    ]
    assert staging.store.failures == []


async def test_stage_cancelled_while_its_event_is_sent_still_submits_its_calculation_then_is_cancelled(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    events = HeldInfrahubEvent()
    staging = build_staging(candidate=candidate, setup=StagingSetup(events=events))
    request = asyncio.create_task(staging.run(schemas=[relabel_manufacturer()]))
    await asyncio.wait_for(events.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    events.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert len(staging.writer.calls) == 1
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert [(call["workflow"], call["parameters"]) for call in staging.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": BRANCH_NAME, "impact_id": staging.impact.uuid})
    ]
    assert staging.store.failures == []


async def test_stage_cancelled_while_its_schema_change_is_stored_still_sends_its_event_and_submits_then_is_cancelled(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    writer = HeldStagedSchemaChangeWriter(staged=STAGED)
    staging = build_staging(candidate=candidate, setup=StagingSetup(writer=writer))
    request = asyncio.create_task(staging.run(schemas=[relabel_manufacturer()]))
    await asyncio.wait_for(writer.waiting.wait(), timeout=HELD_CALL_WAIT_SECONDS)

    request.cancel()
    writer.release.set()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert len(writer.calls) == 1
    assert staging.staged_events() == [(BRANCH_NAME, SCHEMA_CHANGE_ID, USER_ID, REQUEST_ID)]
    assert [(call["workflow"], call["parameters"]) for call in staging.workflow.submit_calls] == [
        (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": BRANCH_NAME, "impact_id": staging.impact.uuid})
    ]
    assert staging.store.failures == []


GLOBAL_SCHEMA_LOCK_NAME = "global.schema"


async def test_stage_reads_and_stores_under_the_global_schema_lock_then_sends_and_submits_after_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    candidate = build_candidate(schema=equivalence_base_schema, schema_root=relabel_manufacturer())
    timeline = LockTimeline()
    branch = Branch(name=BRANCH_NAME)
    impact = build_waiting_staged_impact(branch=BRANCH_NAME, at=Timestamp(STAGED_AT), user_id=USER_ID)
    stager = SchemaChangeStager(
        lock_registry=RecordingLockRegistry(timeline=timeline),
        apply_gate=build_gate_without_apply(),
        candidate_reader=CheckpointingStagingCandidateReader(
            reading=StagingCandidate(branch=branch, candidate=candidate, warnings=[]), timeline=timeline
        ),
        schema_changes=CheckpointingStagedSchemaChangeWriter(
            staged=StagedSchemaChange(schema_change_id=SCHEMA_CHANGE_ID, impact_id=impact.uuid), timeline=timeline
        ),
        event_service=CheckpointingEventService(timeline=timeline),
        submitter=StagedImpactCalculationSubmitter(
            workflow=CheckpointingWorkflow(timeline=timeline), impacts=RecordingImpactStore(impact=impact, journal=[])
        ),
    )

    await stager.stage(
        branch_name=BRANCH_NAME,
        schemas=[relabel_manufacturer()],
        clears=NO_FIELD_CLEARS,
        file_clears=[NO_FIELD_CLEARS],
        account_id=USER_ID,
        context=InfrahubContext.init(
            branch=branch, account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID)
        ),
        request_id=REQUEST_ID,
    )

    assert [event.label for event in timeline.events if event.label is not None] == [
        READ_STAGING_BRANCH,
        READ_CANDIDATE,
        STORE_STAGED_CHANGE,
        SEND_EVENT,
        SUBMIT_CALCULATION,
    ]
    timeline.assert_held_at_checkpoint(GLOBAL_SCHEMA_LOCK_NAME, READ_STAGING_BRANCH)
    timeline.assert_held_at_checkpoint(GLOBAL_SCHEMA_LOCK_NAME, READ_CANDIDATE)
    timeline.assert_held_at_checkpoint(GLOBAL_SCHEMA_LOCK_NAME, STORE_STAGED_CHANGE)
    timeline.assert_not_held_at_checkpoint(GLOBAL_SCHEMA_LOCK_NAME, SEND_EVENT)
    timeline.assert_not_held_at_checkpoint(GLOBAL_SCHEMA_LOCK_NAME, SUBMIT_CALCULATION)
    assert timeline.currently_held() == set()
