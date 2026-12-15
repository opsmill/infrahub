from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.schema_change.staging.discarder import StagedSchemaChangeDiscarder
from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache, StagedSchemaEntry
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeNotFoundError,
    StagedSchemaChangeReplacedError,
)
from tests.adapters.cache import MemoryCache
from tests.adapters.worker_liveness import StaticWorkerLiveness
from tests.unit.core.schema_change.staging.helpers import (
    RecordingDiscardStore,
    SequencedStagedSchemaChangeReader,
    SteppingClock,
)

BRANCH_NAME = "device-serials"
OTHER_BRANCH_NAME = "tag-colors"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
NEW_SCHEMA_CHANGE_ID = "5c7e9a11-3333-4b6c-8d2e-4f6a8b0c1d2e"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
NOW = Timestamp("2026-03-03T10:00:00.000000Z")
GRACE_PERIOD_SECONDS = 60
APPLY_RUNNING = f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running."
NO_STAGED_CHANGE = f"No schema change is staged on branch '{BRANCH_NAME}'."
REPLACED = (
    f"The schema change '{SCHEMA_CHANGE_ID}' is not the one staged on branch '{BRANCH_NAME}'. "
    "Read the staged schema change of the branch again, and review it before you apply or discard it."
)


def build_staged(
    running_apply_started_at: Timestamp | None, schema_change_id: str = SCHEMA_CHANGE_ID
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


def build_staged_schemas() -> StagedSchemaCache:
    """A cache that holds a staged schema for the branch of the discard and for another branch."""
    staged_schemas = StagedSchemaCache()
    for branch_name in (BRANCH_NAME, OTHER_BRANCH_NAME):
        staged_schemas.store(
            branch=branch_name,
            entry=StagedSchemaEntry(
                schema_hash="hash-1",
                default_branch_schema_hash="default-hash-1",
                schema_change_id=SCHEMA_CHANGE_ID,
                schema=SchemaBranch(cache={}, name=branch_name),
            ),
        )
    return staged_schemas


def build_discarder(
    *,
    staged: list[StagedSchemaChangeState | None],
    store: RecordingDiscardStore,
    staged_schemas: StagedSchemaCache | None = None,
) -> StagedSchemaChangeDiscarder:
    return StagedSchemaChangeDiscarder(
        gate=StagedApplyGate(
            schema_changes=SequencedStagedSchemaChangeReader(sequence=staged),
            apply_state_reader=StagedApplyStateReader(
                cache=MemoryCache(),
                worker_liveness=StaticWorkerLiveness(active_worker_ids=set()),
                grace_period_seconds=GRACE_PERIOD_SECONDS,
            ),
            clock=SteppingClock(start=NOW, step_seconds=0),
        ),
        store=store,
        staged_schemas=build_staged_schemas() if staged_schemas is None else staged_schemas,
    )


async def test_discard_deletes_the_schema_change_of_the_request_and_drops_the_staged_schema_of_the_branch() -> None:
    store = RecordingDiscardStore(deletes=True)
    staged_schemas = build_staged_schemas()
    other_entry = staged_schemas.get(branch=OTHER_BRANCH_NAME)
    discarder = build_discarder(
        staged=[build_staged(running_apply_started_at=None)], store=store, staged_schemas=staged_schemas
    )

    await discarder.discard(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert store.discards == [(BRANCH_NAME, SCHEMA_CHANGE_ID)]
    assert staged_schemas.get(branch=BRANCH_NAME) is None
    assert other_entry is not None
    assert staged_schemas.get(branch=OTHER_BRANCH_NAME) is other_entry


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
        message=APPLY_RUNNING,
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
    staged_schemas = build_staged_schemas()
    entry = staged_schemas.get(branch=BRANCH_NAME)
    discarder = build_discarder(
        staged=[build_staged(running_apply_started_at=None), case.second_read],
        store=store,
        staged_schemas=staged_schemas,
    )

    with pytest.raises(case.error, match=f"^{re.escape(case.message)}$"):
        await discarder.discard(branch_name=BRANCH_NAME, schema_change_id=SCHEMA_CHANGE_ID)

    assert store.discards == [(BRANCH_NAME, SCHEMA_CHANGE_ID)]
    assert entry is not None
    assert staged_schemas.get(branch=BRANCH_NAME) is entry
