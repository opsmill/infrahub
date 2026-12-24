"""The merge flows of a branch that holds the start time of a rebase, which a rebase that runs or that stopped leaves."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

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
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeRefusedError
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.tasks import merge_proposed_change
from tests.helpers.schema_load import store_default_branch_schema

from .helpers import components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "rebase-not-ended"
TAG_NAME = "blue"
MERGE_REFUSAL = (
    "A rebase of branch 'rebase-not-ended' is running, or it stopped and Infrahub has not ended it yet. "
    "Request the merge again once the rebase has ended."
)


@dataclass(frozen=True)
class RebasingBranch:
    """A branch that created a tag, then started a rebase that has not ended."""

    default_branch: Branch
    rebase_started_at: str
    account_id: str
    """The account that requests each merge."""


async def read_tag_names(db: InfrahubDatabase, branch: Branch | str) -> list[str]:
    tags = await NodeManager.query(db=db, schema=InfrahubKind.TAG, branch=branch)
    return [tag.name.value for tag in tags]


class TestMergeFlowOfABranchWhoseRebaseHasNotEnded:
    """The refused merges run first and merge nothing; the merge after the end of the rebase then merges the branch."""

    @pytest.fixture(scope="class")
    async def rebasing_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RebasingBranch:
        await store_default_branch_schema(db=db, default_branch=default_branch_scope_class)
        account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
        await account.new(db=db, name="merger", account_type="User", password="MergerPassword123")
        await account.save(db=db)
        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        tag = await Node.init(db=db, schema=InfrahubKind.TAG, branch=branch)
        await tag.new(db=db, name=TAG_NAME)
        await tag.save(db=db)
        rebase_started_at = Timestamp()
        await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=branch, at=rebase_started_at)
        return RebasingBranch(
            default_branch=default_branch_scope_class,
            rebase_started_at=rebase_started_at.to_string(),
            account_id=account.id,
        )

    def context(self, rebasing_branch: RebasingBranch) -> InfrahubContext:
        return InfrahubContext.init(
            branch=rebasing_branch.default_branch,
            account=AccountSession(account_id=rebasing_branch.account_id, auth_type=AuthType.NONE),
        )

    async def assert_nothing_is_merged(self, db: InfrahubDatabase, rebasing_branch: RebasingBranch) -> None:
        stored = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        assert stored.status is BranchStatus.NEED_REBASE
        assert stored.rebase_started_at == rebasing_branch.rebase_started_at
        assert stored.status_before_rebase is BranchStatus.OPEN
        assert await read_tag_names(db=db, branch=rebasing_branch.default_branch) == []
        assert await read_tag_names(db=db, branch=BRANCH_NAME) == [TAG_NAME]

    async def test_branch_merge_is_refused_and_merges_nothing(
        self, db: InfrahubDatabase, rebasing_branch: RebasingBranch, dependency_provider: Provider
    ) -> None:
        async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
            with pytest.raises(MergeRefusedError, match=f"^{re.escape(MERGE_REFUSAL)}$"):
                await merge_branch(branch=BRANCH_NAME, context=self.context(rebasing_branch=rebasing_branch))

        await self.assert_nothing_is_merged(db=db, rebasing_branch=rebasing_branch)
        assert await MergeWriteBlocker(cache=components.cache).get() is None
        assert components.held == []

    async def test_proposed_change_merge_is_refused_and_sets_the_proposed_change_back_to_open(
        self, db: InfrahubDatabase, rebasing_branch: RebasingBranch, dependency_provider: Provider
    ) -> None:
        proposed_change = await Node.init(
            db=db, schema=InfrahubKind.PROPOSEDCHANGE, branch=rebasing_branch.default_branch
        )
        await proposed_change.new(
            db=db,
            name="merge-rebase-not-ended",
            source_branch=BRANCH_NAME,
            destination_branch=rebasing_branch.default_branch.name,
            state=ProposedChangeState.MERGING.value,
        )
        await proposed_change.save(db=db)

        async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
            state = await merge_proposed_change(
                proposed_change_id=proposed_change.id,
                proposed_change_name=proposed_change.name.value,
                context=self.context(rebasing_branch=rebasing_branch),
                return_state=True,
            )

        assert (state.is_failed(), state.message) == (True, MERGE_REFUSAL)
        stored = await NodeManager.get_one(db=db, id=proposed_change.id, kind=CoreProposedChange, raise_on_error=True)
        assert stored.state.value.value == ProposedChangeState.OPEN.value
        assert components.event_service.events == []
        await self.assert_nothing_is_merged(db=db, rebasing_branch=rebasing_branch)

    async def test_branch_merge_after_the_end_of_the_rebase_merges_the_branch(
        self, db: InfrahubDatabase, rebasing_branch: RebasingBranch, dependency_provider: Provider
    ) -> None:
        branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        await RebaseBranchStateStore(db=db, branch_registry=registry).restore(
            branch=branch, user_id=rebasing_branch.account_id
        )

        async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
            await merge_branch(branch=BRANCH_NAME, context=self.context(rebasing_branch=rebasing_branch))

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.MERGED
        assert await read_tag_names(db=db, branch=rebasing_branch.default_branch) == [TAG_NAME]
        await verify_graph(db=db)
