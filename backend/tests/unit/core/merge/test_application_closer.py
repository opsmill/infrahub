from __future__ import annotations

from dataclasses import dataclass

import pytest

from infrahub.core.merge.application_closer import MergeApplicationCloser
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeApplicationType
from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
from infrahub.core.schema_change.models import SchemaChangeApplication
from tests.helpers.merge_application_doubles import (
    APPLICATION_ID,
    CLOSE_MERGE_APPLICATION,
    UNDO_MERGE_COMPLETION,
    MergeStoreCall,
    RecordingMergeApplicationStore,
)

RECORD_AT = "2026-12-09T10:00:00.000000Z"
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
ERROR = "The merge failed."

UNDO = MergeStoreCall(method=UNDO_MERGE_COMPLETION, arguments={"application_id": APPLICATION_ID})


def _application(status: SchemaChangeApplicationStatus) -> MergeApplicationRecord:
    return MergeApplicationRecord(
        application=SchemaChangeApplication(
            uuid=APPLICATION_ID,
            target_branch="main",
            application_type=SchemaChangeApplicationType.MERGE,
            status=status,
            at=RECORD_AT,
            created_at=RECORD_AT,
            created_by="account-1",
            updated_at=RECORD_AT,
            updated_by="account-1",
            source_branch="feature",
        ),
        steps=(),
    )


def _close(status: SchemaChangeApplicationStatus) -> MergeStoreCall:
    return MergeStoreCall(
        method=CLOSE_MERGE_APPLICATION,
        arguments={"application_id": APPLICATION_ID, "status": status, "error": ERROR, "user_id": USER_ID},
    )


@dataclass(frozen=True)
class CloseCase:
    name: str
    stored_status: SchemaChangeApplicationStatus
    status: SchemaChangeApplicationStatus
    """The status that the application is closed with."""

    expected_calls: list[MergeStoreCall]


FAILED = SchemaChangeApplicationStatus.FAILED
ROLLED_BACK = SchemaChangeApplicationStatus.ROLLED_BACK
REFUSED = SchemaChangeApplicationStatus.REFUSED
RUNNING = SchemaChangeApplicationStatus.RUNNING
APPLIED = SchemaChangeApplicationStatus.APPLIED

CLOSE_CASES: list[CloseCase] = [
    CloseCase(name="running_as_failed", stored_status=RUNNING, status=FAILED, expected_calls=[_close(FAILED)]),
    CloseCase(
        name="applied_as_failed_keeps_the_schema_changes_on_the_default_branch",
        stored_status=APPLIED,
        status=FAILED,
        expected_calls=[_close(FAILED)],
    ),
    CloseCase(name="failed_as_failed_is_left_as_it_is", stored_status=FAILED, status=FAILED, expected_calls=[]),
    CloseCase(
        name="rolled_back_as_failed_is_left_as_it_is", stored_status=ROLLED_BACK, status=FAILED, expected_calls=[]
    ),
    CloseCase(name="refused_as_failed_is_left_as_it_is", stored_status=REFUSED, status=FAILED, expected_calls=[]),
    CloseCase(
        name="running_as_rolled_back_has_no_schema_change_on_the_default_branch_to_delete",
        stored_status=RUNNING,
        status=ROLLED_BACK,
        expected_calls=[_close(ROLLED_BACK)],
    ),
    CloseCase(
        name="applied_as_rolled_back_deletes_the_schema_changes_on_the_default_branch_first",
        stored_status=APPLIED,
        status=ROLLED_BACK,
        expected_calls=[UNDO, _close(ROLLED_BACK)],
    ),
    CloseCase(
        name="failed_as_rolled_back_deletes_the_schema_changes_on_the_default_branch_first",
        stored_status=FAILED,
        status=ROLLED_BACK,
        expected_calls=[UNDO, _close(ROLLED_BACK)],
    ),
    CloseCase(
        name="rolled_back_as_rolled_back_is_left_as_it_is",
        stored_status=ROLLED_BACK,
        status=ROLLED_BACK,
        expected_calls=[],
    ),
    CloseCase(
        name="refused_as_rolled_back_is_left_as_it_is", stored_status=REFUSED, status=ROLLED_BACK, expected_calls=[]
    ),
    CloseCase(name="running_as_refused", stored_status=RUNNING, status=REFUSED, expected_calls=[_close(REFUSED)]),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CLOSE_CASES])
async def test_close_writes_what_the_stored_status_of_the_application_needs(case: CloseCase) -> None:
    store = RecordingMergeApplicationStore(order=[])

    await MergeApplicationCloser(merge_applications=store).close(
        application=_application(case.stored_status), status=case.status, error=ERROR, user_id=USER_ID
    )

    assert store.calls == case.expected_calls


@pytest.mark.parametrize("status", [RUNNING, APPLIED])
async def test_close_with_a_status_that_does_not_close_a_merge_is_refused(
    status: SchemaChangeApplicationStatus,
) -> None:
    store = RecordingMergeApplicationStore(order=[])

    with pytest.raises(
        ValueError, match=rf"^The application of a merge cannot be closed with the status {status.value}$"
    ):
        await MergeApplicationCloser(merge_applications=store).close(
            application=_application(RUNNING), status=status, error=ERROR, user_id=USER_ID
        )

    assert store.calls == []
