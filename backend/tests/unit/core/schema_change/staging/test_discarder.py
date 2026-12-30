from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.schema_change.staging.discarder import StagedSchemaChangeDiscarder
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.unit.core.schema_change.staging.helpers import (
    BRANCH_NAME,
    SCHEMA_CHANGE_ID,
    RecordingDiscardStore,
    SequencedStagedSchemaChangeReader,
    SteppingClock,
    build_staged,
)

if TYPE_CHECKING:
    from infrahub.core.schema_change.repository import StagedSchemaChangeState

NEW_SCHEMA_CHANGE_ID = "5c7e9a11-3333-4b6c-8d2e-4f6a8b0c1d2e"
NOW = Timestamp("2026-03-03T10:00:00.000000Z")
GRACE_PERIOD_SECONDS = 60
APPLY_RUNNING = (
    f"Infrahub is applying the staged schema on branch '{BRANCH_NAME}'. Wait until the apply task ends, then retry."
)
APPLY_ENDED = f"The apply on branch '{BRANCH_NAME}' ended during this request. Retry the request."
NO_STAGED_CHANGE = f"Branch '{BRANCH_NAME}' has no staged schema."
REPLACED = (
    f"The schema change '{SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Review the current staged schema before you apply or discard it."
)


def build_discarder(
    *, staged: list[StagedSchemaChangeState | None], store: RecordingDiscardStore
) -> StagedSchemaChangeDiscarder:
    return StagedSchemaChangeDiscarder(
        gate=StagedApplyGate(
            schema_changes=SequencedStagedSchemaChangeReader(sequence=staged),
            apply_state_reader=StagedApplyStateReader(
                cache=MemoryCache(),
                worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
                grace_period_seconds=GRACE_PERIOD_SECONDS,
                lock_namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE,
            ),
            clock=SteppingClock(start=NOW, step_seconds=0),
        ),
        store=store,
    )


async def test_discard_deletes_the_schema_change_of_the_request_in_one_statement() -> None:
    store = RecordingDiscardStore(deletes=True)
    discarder = build_discarder(staged=[build_staged(running_apply_started_at=None)], store=store)

    await discarder.discard(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert store.discards == [(BRANCH_NAME, SCHEMA_CHANGE_ID)]


async def test_discard_is_refused_before_the_statement_while_an_apply_runs() -> None:
    store = RecordingDiscardStore(deletes=True)
    discarder = build_discarder(staged=[build_staged(running_apply_started_at=NOW)], store=store)

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_RUNNING)}$"):
        await discarder.discard(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert store.discards == []


@dataclass(frozen=True)
class DeletedNothingCase:
    name: str
    second_read: StagedSchemaChangeState | None
    error: type[Exception]
    message: str


DELETED_NOTHING_CASES: list[DeletedNothingCase] = [
    DeletedNothingCase(
        name="an_apply_that_started_after_the_first_read",
        second_read=build_staged(running_apply_started_at=NOW),
        error=StagedSchemaChangeApplyUnfinishedError,
        message=APPLY_RUNNING,
    ),
    DeletedNothingCase(
        name="an_apply_that_ended_refused_or_failed_before_the_second_read",
        second_read=build_staged(running_apply_started_at=None),
        error=StagedSchemaChangeApplyUnfinishedError,
        message=APPLY_ENDED,
    ),
    DeletedNothingCase(
        name="a_staged_change_that_is_gone",
        second_read=None,
        error=StagedSchemaChangeNotFoundError,
        message=NO_STAGED_CHANGE,
    ),
    DeletedNothingCase(
        name="a_staged_change_that_a_new_staging_replaced",
        second_read=build_staged(running_apply_started_at=None, schema_change_id=NEW_SCHEMA_CHANGE_ID),
        error=StagedSchemaChangeReplacedError,
        message=REPLACED,
    ),
]


@pytest.mark.parametrize("case", DELETED_NOTHING_CASES, ids=lambda case: case.name)
async def test_discard_whose_statement_deleted_nothing_reads_the_apply_again_and_is_refused_for(
    case: DeletedNothingCase,
) -> None:
    store = RecordingDiscardStore(deletes=False)
    discarder = build_discarder(staged=[build_staged(running_apply_started_at=None), case.second_read], store=store)

    with pytest.raises(case.error, match=f"^{re.escape(case.message)}$"):
        await discarder.discard(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert store.discards == [(BRANCH_NAME, SCHEMA_CHANGE_ID)]
