"""The merge flows of a branch on which a schema change was staged after the merge request was accepted."""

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
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import StagedSchemaChangeRefusedError
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.tasks import merge_proposed_change
from tests.helpers.schema_change import build_seeded_operations
from tests.helpers.schema_load import store_default_branch_schema

from .helpers import components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "staged-after-the-request"
USER_ID = "4f7c2d1e-0b3a-4c5d-8e9f-a1b2c3d4e5f6"
REFUSAL = (
    "A schema change is staged on branch 'staged-after-the-request'. Apply it with SchemaChangeStagedApply or discard "
    "it with SchemaChangeStagedDiscard before you merge the branch."
)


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
        staged = await build_schema_change_repository(db=db).stage_schema_change(
            branch=BRANCH_NAME, operations=build_seeded_operations(nbr_operations=2), at=Timestamp(), user_id=USER_ID
        )
        assert staged is not None
        return StagedBranch(default_branch=default_branch_scope_class, staged_id=staged.schema_change_id)

    def context(self, staged_branch: StagedBranch) -> InfrahubContext:
        return InfrahubContext.init(
            branch=staged_branch.default_branch, account=AccountSession(account_id=USER_ID, auth_type=AuthType.NONE)
        )

    async def read_staged_id(self, db: InfrahubDatabase) -> str | None:
        staged = await build_schema_change_repository(db=db).get_staged_schema_change(branch=BRANCH_NAME)
        return None if staged is None else str(staged.schema_change.uuid)

    async def test_branch_merge_is_refused_and_leaves_the_branch_open(
        self, db: InfrahubDatabase, staged_branch: StagedBranch, dependency_provider: Provider
    ) -> None:
        async with components_of_a_merge(db=db, dependency_provider=dependency_provider) as components:
            with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(REFUSAL)}$"):
                await merge_branch(branch=BRANCH_NAME, context=self.context(staged_branch=staged_branch))

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=components.cache).get() is None
        assert components.held == []
        assert await self.read_staged_id(db=db) == staged_branch.staged_id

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

        assert (state.is_failed(), state.message) == (True, REFUSAL)
        stored = await NodeManager.get_one(db=db, id=proposed_change.id, kind=CoreProposedChange, raise_on_error=True)
        assert stored.state.value.value == ProposedChangeState.OPEN.value
        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=components.cache).get() is None
        assert await self.read_staged_id(db=db) == staged_branch.staged_id

    async def test_branch_merge_after_the_discard_merges_the_branch(
        self, db: InfrahubDatabase, staged_branch: StagedBranch, dependency_provider: Provider
    ) -> None:
        assert await build_schema_change_repository(db=db).discard_staged_schema_change(
            branch=BRANCH_NAME, schema_change_id=staged_branch.staged_id
        )

        async with components_of_a_merge(db=db, dependency_provider=dependency_provider):
            await merge_branch(branch=BRANCH_NAME, context=self.context(staged_branch=staged_branch))

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.MERGED
