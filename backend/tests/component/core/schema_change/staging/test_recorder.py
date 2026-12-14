from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID
from infrahub.core.schema_change.enums import SchemaChangeStatus
from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_repository,
    build_staged_schema_change_recorder,
)
from infrahub.core.schema_change.version_resolver import SchemaChangeVersion
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import SchemaChangeRecordNotFoundError
from tests.component.core.schema_change.helpers import (
    APPLY_REFUSAL_TEXT,
    STAGING_USER_ID,
    stage_with_completed_impact,
    store_applied_schema_change,
)
from tests.helpers.schema_change import build_seeded_operations

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "device-serials"
BRANCHED_FROM = "2026-03-01T08:00:00.000000Z"


async def test_staged_change_applied_after_a_later_load_gets_the_next_version_and_is_listed_first(
    db: InfrahubDatabase, empty_database: None
) -> None:
    repository = build_schema_change_repository(db=db)
    recorder = build_staged_schema_change_recorder(db=db, default_branch_name=DEFAULT_BRANCH_NAME)
    operations = build_seeded_operations(nbr_operations=1)
    first_load = await store_applied_schema_change(
        repository=repository, branch=BRANCH_NAME, operations=operations, version=1
    )
    staged = await stage_with_completed_impact(db=db, branch=BRANCH_NAME, operations=operations)
    later_load = await store_applied_schema_change(
        repository=repository,
        branch=BRANCH_NAME,
        operations=operations,
        version=2,
        parent_id=first_load.schema_change_id,
    )
    apply_at = Timestamp()

    started = await recorder.start(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=apply_at,
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )
    assert started is not None
    version = await recorder.resolve_version(branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM))
    await recorder.complete(started=started, version=version, applied_at=apply_at, user_id=STAGING_USER_ID)

    page = await build_schema_change_history_reader(db=db).list_schema_changes(branch=BRANCH_NAME, limit=10, offset=0)
    assert version == SchemaChangeVersion(version=3, parent_id=later_load.schema_change_id)
    assert [
        (
            entry.schema_change.uuid,
            entry.schema_change.status,
            entry.schema_change.version,
            entry.parent.uuid if entry.parent is not None else None,
        )
        for entry in page.entries
    ] == [
        (staged.schema_change_id, SchemaChangeStatus.APPLIED, 3, later_load.schema_change_id),
        (later_load.schema_change_id, SchemaChangeStatus.APPLIED, 2, first_load.schema_change_id),
        (first_load.schema_change_id, SchemaChangeStatus.APPLIED, 1, None),
    ]
    assert page.entries[0].schema_change.applied_at == apply_at.to_string()


async def test_update_of_an_apply_that_is_no_longer_running_writes_nothing_and_its_completion_raises(
    db: InfrahubDatabase, empty_database: None
) -> None:
    recorder = build_staged_schema_change_recorder(db=db, default_branch_name=DEFAULT_BRANCH_NAME)
    staged = await stage_with_completed_impact(
        db=db, branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=1)
    )
    apply_at = Timestamp()
    started = await recorder.start(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=apply_at,
        branch_schema_changed_at=None,
        user_id=SYSTEM_USER_ID,
    )
    assert started is not None
    assert await recorder.refuse(started=started, text=APPLY_REFUSAL_TEXT, user_id=SYSTEM_USER_ID)

    assert await recorder.start_update(started=started, at=Timestamp()) is False
    with pytest.raises(
        SchemaChangeRecordNotFoundError,
        match=(
            f"^The schema change {staged.schema_change_id}, its application or its parent was deleted before the "
            "schema update completed, so the update was rolled back. Deleting the branch deletes its schema changes.$"
        ),
    ):
        await recorder.complete(
            started=started,
            version=SchemaChangeVersion(version=1, parent_id=None),
            applied_at=apply_at,
            user_id=SYSTEM_USER_ID,
        )

    assert await recorder.fail(started=started, error=APPLY_REFUSAL_TEXT, user_id=SYSTEM_USER_ID) is False
    page = await build_schema_change_history_reader(db=db).list_schema_changes(branch=BRANCH_NAME, limit=10, offset=0)
    assert [(entry.schema_change.uuid, entry.schema_change.status) for entry in page.entries] == [
        (staged.schema_change_id, SchemaChangeStatus.STAGED)
    ]
