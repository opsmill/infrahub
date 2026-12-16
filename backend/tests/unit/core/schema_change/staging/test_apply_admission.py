from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_admission import AdmittedApply, RefusedApply, StagedApplyAdmission
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.exceptions import BranchNeedsRebaseError
from tests.unit.core.schema_change.staging.helpers import (
    CHECK_BRANCH_STATUS,
    READ_BRANCH,
    READ_SCHEMA,
    FixedApplyLockReader,
    FixedBranchReader,
    FixedBranchSchemaReader,
    FixedBranchWriteChecker,
    SequencedStagedSchemaChangeReader,
)

BRANCH_NAME = "device-serials"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
REPLACING_SCHEMA_CHANGE_ID = "5c7e9a11-3333-4b6c-8d2e-4f6a8b0c1d2e"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
REBASE_ERROR = f"Branch '{BRANCH_NAME}' must be rebased before you change it."
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
REPLACED = (
    f"The schema change '{SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Read the staged schema change of the branch again, and review it before you apply or discard it."
)
APPLY_STOPPED = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended. "
    f"Run 'infrahub recover apply {BRANCH_NAME}' to roll it back."
)
APPLY_STOPPED_WITHOUT_LOCK = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' stopped before it ended, "
    f"and no worker holds its lock. Run 'infrahub recover apply {BRANCH_NAME} --force' to roll it back."
)


def build_staged(schema_change_id: str = SCHEMA_CHANGE_ID) -> StagedSchemaChangeState:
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
        running_apply_started_at=None,
    )


STAGED = build_staged()


@dataclass(frozen=True)
class AdmissionSetup:
    branch_status: BranchStatus = BranchStatus.OPEN
    staged: list[StagedSchemaChangeState | None] = field(default_factory=lambda: [STAGED])
    """What each read of the staged schema change finds, in order; the last one repeats."""

    status_error: Exception | None = None


@dataclass
class Admission:
    admission: StagedApplyAdmission
    branch: Branch
    journal: list[str]


def build_admission(setup: AdmissionSetup) -> Admission:
    journal: list[str] = []
    branch = Branch(name=BRANCH_NAME, status=setup.branch_status)
    gate = StagedApplyGate(
        schema_changes=SequencedStagedSchemaChangeReader(sequence=setup.staged),
        branch_reader=FixedBranchReader(branches=[branch], journal=[]),
        lock_reader=FixedApplyLockReader(),
    )
    admission = StagedApplyAdmission(
        gate=gate,
        branch_reader=FixedBranchReader(branches=[branch], journal=journal),
        status_checker=FixedBranchWriteChecker(journal=journal, error=setup.status_error),
        schema_reader=FixedBranchSchemaReader(
            states={
                BRANCH_NAME: BranchSchemaState(
                    branch=branch, schema=SchemaBranch(cache={}, name=BRANCH_NAME), schema_hash="hash"
                )
            },
            journal=journal,
        ),
    )
    return Admission(admission=admission, branch=branch, journal=journal)


async def test_admit_returns_the_branch_and_the_staged_change_once_every_check_passes() -> None:
    admission = build_admission(setup=AdmissionSetup())

    admitted = await admission.admission.admit(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert admitted == AdmittedApply(branch=admission.branch, staged=STAGED)
    assert admission.journal == [READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA]


@dataclass(frozen=True)
class RefusedAdmissionCase:
    name: str
    setup: AdmissionSetup
    expected_text: str
    expected_journal: list[str]


REFUSED_ADMISSION_CASES: list[RefusedAdmissionCase] = [
    RefusedAdmissionCase(
        name="a_branch_still_applying",
        setup=AdmissionSetup(branch_status=BranchStatus.APPLYING),
        expected_text=APPLY_STOPPED_WITHOUT_LOCK,
        expected_journal=[READ_BRANCH],
    ),
    RefusedAdmissionCase(
        name="a_branch_whose_apply_failed",
        setup=AdmissionSetup(branch_status=BranchStatus.APPLY_FAILED),
        expected_text=APPLY_STOPPED,
        expected_journal=[READ_BRANCH],
    ),
    RefusedAdmissionCase(
        name="a_branch_status_that_blocks",
        setup=AdmissionSetup(status_error=BranchNeedsRebaseError(identifier=BRANCH_NAME, message=REBASE_ERROR)),
        expected_text=REBASE_ERROR,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS],
    ),
    RefusedAdmissionCase(
        name="a_staged_change_replaced_while_the_apply_waited_for_the_locks",
        setup=AdmissionSetup(staged=[build_staged(schema_change_id=REPLACING_SCHEMA_CHANGE_ID)]),
        expected_text=REPLACED,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA],
    ),
    RefusedAdmissionCase(
        name="a_staged_change_discarded_while_the_apply_waited_for_the_locks",
        setup=AdmissionSetup(staged=[None]),
        expected_text=NO_STAGED_CHANGE,
        expected_journal=[READ_BRANCH, CHECK_BRANCH_STATUS, READ_SCHEMA],
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_ADMISSION_CASES])
async def test_admit_refuses(case: RefusedAdmissionCase) -> None:
    admission = build_admission(setup=case.setup)

    admitted = await admission.admission.admit(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert admitted == RefusedApply(text=case.expected_text)
    assert admission.journal == case.expected_journal


async def test_admit_refuses_a_branch_still_applying_that_the_check_before_the_locks_lets_through() -> None:
    admission = build_admission(setup=AdmissionSetup(branch_status=BranchStatus.APPLYING))

    before_locks = await admission.admission.check_before_locks(
        branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID
    )
    admitted = await admission.admission.admit(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert (before_locks, admitted) == (None, RefusedApply(text=APPLY_STOPPED_WITHOUT_LOCK))


async def test_check_before_the_locks_returns_the_refusal_of_the_reviewed_change_check() -> None:
    admission = build_admission(setup=AdmissionSetup(staged=[None]))

    refused = await admission.admission.check_before_locks(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert refused == RefusedApply(text=NO_STAGED_CHANGE)
    assert admission.journal == []
