from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.impact_repository import build_running_staged_impact
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter
from infrahub.core.schema_change.staging.recalculator import StagedImpactRecalculator
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedDuringRecalculationError,
)
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.unit.core.schema_change.staging.helpers import (
    FixedBranchReader,
    RecordingImpactStore,
    SequencedStagedSchemaChangeReader,
    build_running_application_lock_reader,
)

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
NEW_SCHEMA_CHANGE_ID = "5c7e9a11-3333-4b6c-8d2e-4f6a8b0c1d2e"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
NOW = Timestamp("2026-03-03T10:00:00.000000Z")
APPLY_RUNNING = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. "
    "Wait until the task 'Apply the staged schema change' of the branch ends, then retry."
)
APPLY_ENDED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' was running when this request ran, and has ended "
    "since. Retry the request."
)
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
REPLACED_DURING_RECALCULATION = (
    f"The schema change staged on branch '{BRANCH_NAME}' was replaced while its impact was being recalculated, so no "
    "impact was recalculated. Recalculate again to recalculate the impact of the schema change staged now."
)


def build_staged(
    *, running_apply_started_at: Timestamp | None = None, schema_change_id: str = SCHEMA_CHANGE_ID
) -> StagedSchemaChangeState:
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=schema_change_id,
            branch=BRANCH_NAME,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add the serial of a device",
            format_version=1,
            created_at=STAGED_AT,
            created_by=USER_ID,
            updated_at=STAGED_AT,
            updated_by=USER_ID,
        ),
        operations=(),
        running_apply_started_at=running_apply_started_at,
    )


@dataclass
class Recalculation:
    recalculator: StagedImpactRecalculator
    store: RecordingImpactStore
    workflow: ContextRecordingWorkflow
    schema_changes: SequencedStagedSchemaChangeReader

    async def run(self) -> str:
        task = await self.recalculator.recalculate(
            branch_name=BRANCH_NAME,
            user_id=USER_ID,
            context=InfrahubContext.init(
                branch=Branch(name=BRANCH_NAME),
                account=AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=USER_ID),
            ),
        )
        return str(task.id)


def build_recalculation(*, reads: list[StagedSchemaChangeState | None], replaces: bool) -> Recalculation:
    """Build a recalculation whose reads of the staged change return `reads` in order, and whose impact replacement writes when `replaces`."""
    store = RecordingImpactStore(
        impact=build_running_staged_impact(branch=BRANCH_NAME, at=NOW, user_id=USER_ID) if replaces else None,
        journal=[],
    )
    workflow = ContextRecordingWorkflow()
    schema_changes = SequencedStagedSchemaChangeReader(sequence=reads)
    return Recalculation(
        recalculator=StagedImpactRecalculator(
            gate=StagedApplyGate(
                schema_changes=schema_changes,
                branch_reader=FixedBranchReader(branches=[Branch(name=BRANCH_NAME)], journal=[]),
                lock_reader=build_running_application_lock_reader(),
            ),
            submitter=StagedImpactCalculationSubmitter(workflow=workflow, impacts=store),
        ),
        store=store,
        workflow=workflow,
        schema_changes=schema_changes,
    )


async def test_recalculation_replaces_the_impact_of_the_staged_change_and_returns_the_task_of_its_calculation() -> None:
    recalculation = build_recalculation(reads=[build_staged()], replaces=True)

    task_id = await recalculation.run()

    assert [task_id] == recalculation.workflow.task_ids
    assert [(replacement.branch, replacement.schema_change_id) for replacement in recalculation.store.replacements] == [
        (BRANCH_NAME, SCHEMA_CHANGE_ID)
    ]


@dataclass(frozen=True)
class RefusedRecalculationCase:
    name: str
    reads: list[StagedSchemaChangeState | None]
    replaces: bool
    error: type[Exception]
    expected_message: str


REFUSED_RECALCULATION_CASES: list[RefusedRecalculationCase] = [
    RefusedRecalculationCase(
        name="no_staged_change",
        reads=[None],
        replaces=True,
        error=StagedSchemaChangeNotFoundError,
        expected_message=NO_STAGED_CHANGE,
    ),
    RefusedRecalculationCase(
        name="running_apply",
        reads=[build_staged(running_apply_started_at=NOW)],
        replaces=True,
        error=StagedSchemaChangeApplyUnfinishedError,
        expected_message=APPLY_RUNNING,
    ),
    RefusedRecalculationCase(
        name="staged_change_gone_after_the_read",
        reads=[build_staged(), None],
        replaces=False,
        error=StagedSchemaChangeNotFoundError,
        expected_message=NO_STAGED_CHANGE,
    ),
    RefusedRecalculationCase(
        name="staged_change_replaced_after_the_read",
        reads=[build_staged(), build_staged(schema_change_id=NEW_SCHEMA_CHANGE_ID)],
        replaces=False,
        error=StagedSchemaChangeReplacedDuringRecalculationError,
        expected_message=REPLACED_DURING_RECALCULATION,
    ),
    RefusedRecalculationCase(
        name="apply_started_after_the_read",
        reads=[build_staged(), build_staged(running_apply_started_at=NOW)],
        replaces=False,
        error=StagedSchemaChangeApplyUnfinishedError,
        expected_message=APPLY_RUNNING,
    ),
    RefusedRecalculationCase(
        name="apply_that_the_replacement_found_ended_before_the_next_read",
        reads=[build_staged(), build_staged()],
        replaces=False,
        error=StagedSchemaChangeApplyUnfinishedError,
        expected_message=APPLY_ENDED,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_RECALCULATION_CASES])
async def test_recalculation_is_refused_with_what_the_reads_of_the_staged_change_find(
    case: RefusedRecalculationCase,
) -> None:
    recalculation = build_recalculation(reads=case.reads, replaces=case.replaces)

    with pytest.raises(case.error, match=f"^{re.escape(case.expected_message)}$"):
        await recalculation.run()

    assert (recalculation.workflow.submit_calls, recalculation.schema_changes.nbr_reads) == ([], len(case.reads))
