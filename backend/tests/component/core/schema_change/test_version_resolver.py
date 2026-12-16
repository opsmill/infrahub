from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.enums import SchemaChangeStatus
from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_repository,
    build_schema_change_version_resolver,
)
from infrahub.core.schema_change.version_resolver import SchemaChangeVersion
from infrahub.core.timestamp import Timestamp
from tests.component.core.schema_change.helpers import (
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
    started = await repository.start_staged_apply(
        schema_change_id=staged.schema_change_id,
        branch=BRANCH_NAME,
        at=apply_at,
        branch_schema_changed_at=None,
        user_id=STAGING_USER_ID,
    )
    assert started is not None

    version = await build_schema_change_version_resolver(db=db, default_branch_name=DEFAULT_BRANCH_NAME).resolve_next(
        branch=Branch(name=BRANCH_NAME, branched_from=BRANCHED_FROM)
    )
    assert await repository.mark_staged_applied(
        application_id=started.application_id,
        version=version.version,
        parent_id=version.parent_id,
        applied_at=apply_at,
        user_id=STAGING_USER_ID,
    )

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
