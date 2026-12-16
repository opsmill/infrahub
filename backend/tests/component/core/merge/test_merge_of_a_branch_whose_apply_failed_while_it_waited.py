"""The merge flow refuses a branch whose apply failed while the merge waited for the global graph lock."""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import merge_branch
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.exceptions import StagedApplyRecoveryRequiredError
from infrahub.lock import GLOBAL_GRAPH_LOCK
from tests.helpers.lock import graph_lock_held_by_another_task, wait_until_waiting
from tests.helpers.schema_load import store_default_branch_schema

from .helpers import components_of_a_merge

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.lock import LockTimeline

BRANCH_NAME = "apply-failed-while-the-merge-waits"
USER_ID = "8a1e6c3f-2d4b-4e7a-9c05-b3f1d2e4a6c8"
WAIT_SECONDS = 30


@pytest.fixture
async def held_graph_lock(recording_lock_timeline: LockTimeline) -> AsyncGenerator[asyncio.Event]:
    """Hold the global graph lock from another task until the test sets the yielded event, or until teardown."""
    async with graph_lock_held_by_another_task() as release_graph_lock:
        yield release_graph_lock


@pytest.mark.parametrize("failed_branch", ["source", "destination"])
async def test_branch_merge_is_refused_for_an_apply_that_failed_while_it_waited_for_the_graph_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    recording_lock_timeline: LockTimeline,
    held_graph_lock: asyncio.Event,
    failed_branch: str,
) -> None:
    """The failed apply stands for one that held the schema lock when the merge checked the write blocks."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await create_branch(branch_name=BRANCH_NAME, db=db)
    failed_branch_name = BRANCH_NAME if failed_branch == "source" else default_branch.name
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
    )

    async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
        merge_write_blocker = MergeWriteBlocker(cache=components.cache)
        merge = asyncio.create_task(merge_branch(branch=BRANCH_NAME, context=context))
        await wait_until_waiting(timeline=recording_lock_timeline, name=GLOBAL_GRAPH_LOCK)
        assert await merge_write_blocker.get() is not None
        await StoredStagedApplyBranchStatusWriter(
            db=db, write_blocker=StagedApplyWriteBlocker(cache=components.cache)
        ).mark_apply_failed(branch=await Branch.get_by_name(db=db, name=failed_branch_name))
        held_graph_lock.set()

        refusal = SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR.format(branch=failed_branch_name)
        with pytest.raises(StagedApplyRecoveryRequiredError, match=f"^{re.escape(refusal)}$"):
            await asyncio.wait_for(merge, timeout=WAIT_SECONDS)

        assert await merge_write_blocker.get() is None
        assert components.held == []
    statuses = {
        name: (await Branch.get_by_name(db=db, name=name)).status for name in (BRANCH_NAME, default_branch.name)
    }
    assert statuses == {
        BRANCH_NAME: BranchStatus.APPLY_FAILED if failed_branch == "source" else BranchStatus.OPEN,
        default_branch.name: BranchStatus.APPLY_FAILED if failed_branch == "destination" else BranchStatus.OPEN,
    }
