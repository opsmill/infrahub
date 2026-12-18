"""The merge flows of a branch on which a schema change was staged after the merge request was accepted."""

from __future__ import annotations

import asyncio
import contextvars
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import merge_branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.protocols import CoreProposedChange
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.exceptions import StagedSchemaChangeRefusedError
from infrahub.lock import GLOBAL_GRAPH_LOCK
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.tasks import merge_proposed_change
from tests.helpers.lock import wait_until_waiting
from tests.helpers.schema_change import read_staged_id, stage_seeded_change
from tests.helpers.schema_load import store_default_branch_schema

from .helpers import components_of_a_merge

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.lock import LockTimeline

BRANCH_NAME = "staged-after-the-request"
USER_ID = "4f7c2d1e-0b3a-4c5d-8e9f-a1b2c3d4e5f6"
BRANCH_MERGE_REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the branch."
)
PROPOSED_CHANGE_MERGE_REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the proposed change."
)
STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME = "staged-while-the-merge-waits"
WAIT_SECONDS = 30


@dataclass(frozen=True)
class StagedBranch:
    default_branch: Branch
    staged_id: str


class TestMergeFlowOfABranchWithAStagedSchemaChange:
    """The refused merges run first and leave the branch open; the merge after the discard then merges it."""

    @pytest.fixture(scope="class")
    async def staged_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> StagedBranch:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        await create_branch(branch_name=BRANCH_NAME, db=db)
        staged = await stage_seeded_change(db=db, branch_name=BRANCH_NAME, user_id=USER_ID)
        return StagedBranch(default_branch=default_branch_scope_class, staged_id=staged.schema_change_id)

    def context(self, staged_branch: StagedBranch) -> InfrahubContext:
        return InfrahubContext.init(
            branch=staged_branch.default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
        )

    async def test_branch_merge_is_refused_and_leaves_the_branch_open(
        self, db: InfrahubDatabase, staged_branch: StagedBranch, dependency_provider: Provider
    ) -> None:
        async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
            refusal = BRANCH_MERGE_REFUSAL.format(branch=BRANCH_NAME)
            with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(refusal)}$"):
                await merge_branch(branch=BRANCH_NAME, context=self.context(staged_branch=staged_branch))

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=components.cache).get() is None
        assert components.held == []
        assert await read_staged_id(db=db, branch_name=BRANCH_NAME) == staged_branch.staged_id

    async def test_proposed_change_merge_is_refused_and_sets_the_proposed_change_back_to_open(
        self, db: InfrahubDatabase, staged_branch: StagedBranch, dependency_provider: Provider
    ) -> None:
        proposed_change = await Node.init(
            db=db, schema=InfrahubKind.PROPOSEDCHANGE, branch=staged_branch.default_branch
        )
        await proposed_change.new(
            db=db,
            name="merge-staged-after-the-request",
            source_branch=BRANCH_NAME,
            destination_branch=staged_branch.default_branch.name,
            state=ProposedChangeState.MERGING.value,
        )
        await proposed_change.save(db=db)

        async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
            state = await merge_proposed_change(
                proposed_change_id=proposed_change.id,
                proposed_change_name=proposed_change.name.value,
                context=self.context(staged_branch=staged_branch),
                return_state=True,
            )

        assert (state.is_failed(), state.message) == (True, PROPOSED_CHANGE_MERGE_REFUSAL.format(branch=BRANCH_NAME))
        stored = await NodeManager.get_one(db=db, id=proposed_change.id, kind=CoreProposedChange, raise_on_error=True)
        assert stored.state.value.value == ProposedChangeState.OPEN.value
        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=components.cache).get() is None
        assert await read_staged_id(db=db, branch_name=BRANCH_NAME) == staged_branch.staged_id

    async def test_branch_merge_after_the_discard_merges_the_branch(
        self, db: InfrahubDatabase, staged_branch: StagedBranch, dependency_provider: Provider
    ) -> None:
        assert await build_schema_change_repository(db=db).discard_staged_schema_change(
            branch=BRANCH_NAME, schema_change_id=staged_branch.staged_id
        )

        async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
            await merge_branch(branch=BRANCH_NAME, context=self.context(staged_branch=staged_branch))

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.MERGED


@pytest.fixture
async def held_graph_lock(recording_lock_timeline: LockTimeline) -> AsyncGenerator[asyncio.Event]:
    """Hold the global graph lock from another task until the test sets the yielded event, or until teardown."""
    graph_lock_held = asyncio.Event()
    release_graph_lock = asyncio.Event()

    async def hold_graph_lock() -> None:
        async with lock.registry.global_graph_lock():
            graph_lock_held.set()
            await release_graph_lock.wait()

    # A task of its own context, so that the merge does not share its hold of the lock.
    holder_task = asyncio.create_task(hold_graph_lock(), context=contextvars.Context())
    await asyncio.wait_for(graph_lock_held.wait(), timeout=WAIT_SECONDS)
    yield release_graph_lock
    release_graph_lock.set()
    await holder_task


async def test_branch_merge_is_refused_for_a_schema_change_staged_while_it_waited_for_the_graph_lock(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    recording_lock_timeline: LockTimeline,
    held_graph_lock: asyncio.Event,
) -> None:
    """The staging stands for one that checked the branch before the merge blocked writes, and wrote while the merge waited."""
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await create_branch(branch_name=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME, db=db)
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
    )

    async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
        write_blocker = MergeWriteBlocker(cache=components.cache)
        merge = asyncio.create_task(merge_branch(branch=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME, context=context))
        await wait_until_waiting(timeline=recording_lock_timeline, name=GLOBAL_GRAPH_LOCK)
        assert await write_blocker.get() is not None
        staged = await stage_seeded_change(db=db, branch_name=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME, user_id=USER_ID)
        held_graph_lock.set()

        refusal = BRANCH_MERGE_REFUSAL.format(branch=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME)
        with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(refusal)}$"):
            await asyncio.wait_for(merge, timeout=WAIT_SECONDS)

        assert await write_blocker.get() is None
        assert components.held == []
    branch = await Branch.get_by_name(db=db, name=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME)
    assert branch.status is BranchStatus.OPEN
    assert await read_staged_id(db=db, branch_name=STAGED_WHILE_THE_MERGE_WAITS_BRANCH_NAME) == staged.schema_change_id
