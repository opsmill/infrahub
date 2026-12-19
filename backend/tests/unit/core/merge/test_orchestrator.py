from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.merge.application_closer import FailedMergeApplication
from infrahub.core.merge.orchestrator import build_failed_merge_application, refuse_merge_under_protection
from infrahub.core.merge.write_blocker import MergeProtection, MergeProtectionState
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication
from infrahub.exceptions import (
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeRecoveryRequiredError,
    MergeRefusedError,
    MergeSchemaChangesRefusedError,
)

RECORD_AT = "2026-12-09T10:00:00.000000Z"
SCHEMA_CHANGE_REFUSAL_TEXT = (
    "Schema change 'testcar_color_add' (version 2): The default branch removed the attribute 'color' of 'TestCar', "
    "which the branch changed. Remove it on the branch as well."
)
CONSTRAINT_REFUSAL_TEXT = (
    "Cannot merge because data constraints failed. "
    "See the pre-merge results on the source branch for details you have permission to view."
)
CONFLICT_TEXT = "Unable to merge the branch 'feature', conflict resolution missing: data/car-1/color"
ROLLED_BACK_TEXT = (
    "Failed to merge branch 'feature'. The merge was rolled back and the default branch is unchanged. Fix the cause "
    "and merge again."
)
NOT_ROLLED_BACK_TEXT = (
    "Failed to merge branch 'feature'. The merge could not be rolled back. An administrator runs "
    "`infrahub recover merge`, or `infrahub recover merge --force` when it finds nothing to recover."
)
APPLICATION = MergeApplicationRecord(
    application=SchemaChangeApplication(
        uuid="application-1",
        branch="main",
        application_type=SchemaChangeApplicationType.MERGE,
        status=SchemaChangeApplicationStatus.RUNNING,
        at=RECORD_AT,
        created_at=RECORD_AT,
        created_by="account-1",
        updated_at=RECORD_AT,
        updated_by="account-1",
        source_branch="feature",
    ),
    steps=(),
)


def test_a_merge_goes_on_without_a_protection() -> None:
    refuse_merge_under_protection(protection=None, source_branch="branch-c")


def test_a_merge_goes_on_under_its_own_protection() -> None:
    """The merge flow can run again for the branch whose merge set the protection."""
    refuse_merge_under_protection(
        protection=MergeProtection(branch="branch-c", state=MergeProtectionState.MERGING), source_branch="branch-c"
    )


def test_the_merge_of_another_branch_in_progress_refuses_the_merge() -> None:
    with pytest.raises(MergeRefusedError, match=r"^Cannot merge a branch while a merge is in progress\.$"):
        refuse_merge_under_protection(
            protection=MergeProtection(branch="branch-a", state=MergeProtectionState.MERGING),
            source_branch="branch-c",
        )


def test_a_failed_merge_of_another_branch_asks_for_recovery() -> None:
    """A failed merge needs an administrator, so it is not reported as a merge in progress."""
    with pytest.raises(
        MergeRecoveryRequiredError,
        match=(
            r"^Cannot merge, because the merge of branch branch-a failed and left the default branch protected\. "
            r"An administrator must run `infrahub recover merge` before another merge\.$"
        ),
    ) as refusal:
        refuse_merge_under_protection(
            protection=MergeProtection(branch="branch-a", state=MergeProtectionState.MERGE_FAILED),
            source_branch="branch-c",
        )

    assert (refusal.value.identifier, refusal.value.merging_branch) == ("branch-c", "branch-a")


@dataclass(frozen=True)
class FailedApplicationCase:
    name: str
    error: Exception
    graph_merged: bool
    expected_status: SchemaChangeApplicationStatus
    expected_reverted_error: str
    expected_failed_error: str


FAILED_APPLICATION_CASES: list[FailedApplicationCase] = [
    FailedApplicationCase(
        name="refusal_of_the_schema_changes_keeps_its_text",
        error=MergeSchemaChangesRefusedError(SCHEMA_CHANGE_REFUSAL_TEXT),
        graph_merged=False,
        expected_status=SchemaChangeApplicationStatus.REFUSED,
        expected_reverted_error=SCHEMA_CHANGE_REFUSAL_TEXT,
        expected_failed_error=SCHEMA_CHANGE_REFUSAL_TEXT,
    ),
    FailedApplicationCase(
        name="constraint_refusal_keeps_its_advice",
        error=MergeConstraintsViolatedError(violations=[], schema_conflicts=[], result_stored=True),
        graph_merged=False,
        expected_status=SchemaChangeApplicationStatus.REFUSED,
        expected_reverted_error=CONSTRAINT_REFUSAL_TEXT,
        expected_failed_error=CONSTRAINT_REFUSAL_TEXT,
    ),
    FailedApplicationCase(
        name="unresolved_conflict_keeps_its_path",
        error=MergeConflictsUnresolvedError(conflict_paths=["data/car-1/color"], branch_name="feature"),
        graph_merged=False,
        expected_status=SchemaChangeApplicationStatus.REFUSED,
        expected_reverted_error=CONFLICT_TEXT,
        expected_failed_error=CONFLICT_TEXT,
    ),
    FailedApplicationCase(
        name="failure_after_the_first_write_gets_the_text_of_the_failed_merge",
        error=RuntimeError("connection lost"),
        graph_merged=True,
        expected_status=SchemaChangeApplicationStatus.ROLLED_BACK,
        expected_reverted_error=ROLLED_BACK_TEXT,
        expected_failed_error=NOT_ROLLED_BACK_TEXT,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FAILED_APPLICATION_CASES])
def test_build_failed_merge_application(test_case: FailedApplicationCase) -> None:
    assert build_failed_merge_application(
        application=APPLICATION,
        error=test_case.error,
        branch_name="feature",
        graph_merged=test_case.graph_merged,
    ) == FailedMergeApplication(
        record=APPLICATION,
        reverted_status=test_case.expected_status,
        reverted_error=test_case.expected_reverted_error,
        failed_error=test_case.expected_failed_error,
    )
