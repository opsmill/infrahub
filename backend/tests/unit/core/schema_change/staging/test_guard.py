from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from infrahub.core.schema_change.enums import SchemaChangeSource, SchemaChangeStatus
from infrahub.core.schema_change.models import SchemaChange
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard
from infrahub.exceptions import StagedSchemaChangeRefusedError
from tests.unit.core.schema_change.staging.helpers import FixedStagedSchemaChangeReader

BRANCH_NAME = "device-serials"
OTHER_BRANCH_NAME = "site-codes"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
REFUSAL = (
    "A schema change is staged on branch 'device-serials'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard, or retry with force set to true."
)
BRANCH_MERGE_REFUSAL = (
    "A schema change is staged on branch 'device-serials'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the branch."
)
PROPOSED_CHANGE_MERGE_REFUSAL = (
    "A schema change is staged on branch 'device-serials'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the proposed change."
)

STAGED = StagedSchemaChangeState(
    schema_change=SchemaChange(
        uuid="18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d",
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
    running_apply_started_at=None,
)


def build_guard() -> StagedSchemaChangeGuard:
    return StagedSchemaChangeGuard(schema_changes=FixedStagedSchemaChangeReader(staged={BRANCH_NAME: STAGED}))


async def test_refuses_a_branch_with_a_staged_change_without_force() -> None:
    with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(REFUSAL)}$"):
        await build_guard().refuse_unless_forced(branch=BRANCH_NAME, force=False)


@dataclass(frozen=True)
class AcceptedCase:
    name: str
    branch: str
    force: bool


ACCEPTED_CASES: list[AcceptedCase] = [
    AcceptedCase(name="staged_change_with_force", branch=BRANCH_NAME, force=True),
    AcceptedCase(name="no_staged_change_without_force", branch=OTHER_BRANCH_NAME, force=False),
    AcceptedCase(name="no_staged_change_with_force", branch=OTHER_BRANCH_NAME, force=True),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in ACCEPTED_CASES])
async def test_accepts_a_forced_request_and_a_branch_without_a_staged_change(case: AcceptedCase) -> None:
    await build_guard().refuse_unless_forced(branch=case.branch, force=case.force)


async def test_refuses_the_merge_of_a_branch_with_a_staged_change() -> None:
    with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(BRANCH_MERGE_REFUSAL)}$"):
        await build_guard().refuse_branch_merge(branch=BRANCH_NAME)


async def test_refuses_the_merge_of_a_proposed_change_of_a_branch_with_a_staged_change() -> None:
    with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(PROPOSED_CHANGE_MERGE_REFUSAL)}$"):
        await build_guard().refuse_proposed_change_merge(branch=BRANCH_NAME)


async def test_accepts_the_merges_of_a_branch_without_a_staged_change() -> None:
    guard = build_guard()

    await guard.refuse_branch_merge(branch=OTHER_BRANCH_NAME)
    await guard.refuse_proposed_change_merge(branch=OTHER_BRANCH_NAME)


@pytest.mark.parametrize(
    ("proposed_change_id", "expected_refusal"),
    [
        pytest.param(None, BRANCH_MERGE_REFUSAL, id="branch_merge"),
        pytest.param("2b4d6f80-1111-4c3e-9a5b-7d9f1b3d5e70", PROPOSED_CHANGE_MERGE_REFUSAL, id="proposed_change_merge"),
    ],
)
async def test_refuses_a_merge_with_the_text_of_its_entry_point(
    proposed_change_id: str | None, expected_refusal: str
) -> None:
    with pytest.raises(StagedSchemaChangeRefusedError, match=f"^{re.escape(expected_refusal)}$"):
        await build_guard().refuse_merge(branch=BRANCH_NAME, proposed_change_id=proposed_change_id)
