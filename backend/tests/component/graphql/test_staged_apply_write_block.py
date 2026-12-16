"""The block of every write on a branch whose apply of a staged schema change runs or failed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR,
    SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR,
)
from infrahub.core.schema_change.staging.apply_branch_status import StoredStagedApplyBranchStatusWriter
from infrahub.core.schema_change.staging.apply_write_blocker import StagedApplyWriteBlocker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import raise_on_mutation_for_branch_status
from infrahub.services import InfrahubServices
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.graphql import graphql

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "branch-with-a-staged-apply"
TAG_NAME = "written-during-the-apply"
CREATE_TAG = (
    """
mutation {
    BuiltinTagCreate(data: { name: { value: "%s" } }) { ok }
}
"""
    % TAG_NAME
)


async def _create_tag(
    db: InfrahubDatabase, branch: Branch, session_admin: AccountSession, service: InfrahubServices
) -> ExecutionResult:
    """Send the mutation through the branch status middleware, as the GraphQL endpoint does."""
    branch.update_schema_hash()
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session_admin, service=service)
    return await graphql(
        schema=gql_params.schema,
        source=CREATE_TAG,
        context_value=gql_params.context,
        middleware=[raise_on_mutation_for_branch_status],
    )


@dataclass(frozen=True)
class BlockCase:
    name: str
    status: BranchStatus
    expected_message: str


BLOCK_CASES: list[BlockCase] = [
    BlockCase(
        name="apply_that_runs",
        status=BranchStatus.APPLYING,
        expected_message=SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR.format(branch=BRANCH_NAME),
    ),
    BlockCase(
        name="apply_that_failed",
        status=BranchStatus.APPLY_FAILED,
        expected_message=SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR.format(branch=BRANCH_NAME),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in BLOCK_CASES])
async def test_data_write_on_a_branch_whose_apply_did_not_end_is_refused_with_what_to_do(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    case: BlockCase,
) -> None:
    cache = MemoryCache()
    service = await InfrahubServices.new(
        database=db, message_bus=BusRecorder(), workflow=WorkflowRecorder(), cache=cache
    )
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    writer = StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=cache))
    if case.status == BranchStatus.APPLYING:
        await writer.mark_applying(branch=branch)
    else:
        await writer.mark_apply_failed(branch=branch)

    result = await _create_tag(db=db, branch=branch, session_admin=session_admin, service=service)

    assert [error.message for error in result.errors or []] == [case.expected_message]
    assert await NodeManager.query(db=db, schema=InfrahubKind.TAG, branch=branch) == []


async def test_data_write_on_a_branch_is_accepted_once_its_apply_reopened_it(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
) -> None:
    cache = MemoryCache()
    service = await InfrahubServices.new(
        database=db, message_bus=BusRecorder(), workflow=WorkflowRecorder(), cache=cache
    )
    branch = await create_branch(db=db, branch_name=BRANCH_NAME)
    writer = StoredStagedApplyBranchStatusWriter(db=db, write_blocker=StagedApplyWriteBlocker(cache=cache))
    await writer.mark_applying(branch=branch)
    await writer.reopen(branch=branch, status=BranchStatus.OPEN)

    result = await _create_tag(db=db, branch=branch, session_admin=session_admin, service=service)

    assert result.errors is None
    assert [tag.name.value for tag in await NodeManager.query(db=db, schema=InfrahubKind.TAG, branch=branch)] == [
        TAG_NAME
    ]
