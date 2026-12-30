from __future__ import annotations

from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from helpers import Deadline, generate_random_branch_name
from playwright.async_api import expect

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode
    from playwright.async_api import Page

pytestmark = pytest.mark.shard_branches_repo

DISCARD_STAGED_CHANGE = """
mutation Discard($id: String!) {
    SchemaChangeStagedDiscard(schema_change_id: $id) { ok }
}
"""


@pytest.fixture
async def change_with_validator(
    infrahub_client: InfrahubClient, check_device_instances: None
) -> AsyncGenerator[tuple[InfrahubNode, InfrahubNode]]:
    branch = generate_random_branch_name("pc-merge")
    async with AsyncExitStack() as cleanup:
        await infrahub_client.branch.create(branch_name=branch, sync_with_git=False)
        cleanup.push_async_callback(infrahub_client.branch.delete, branch_name=branch)
        change = await infrahub_client.create(
            kind="CoreProposedChange", name=branch, source_branch=branch, destination_branch="main"
        )
        await change.save()
        cleanup.push_async_callback(change.delete)
        # An empty branch still runs an import check for each repository, even with Git sync off.
        repositories = await infrahub_client.all(kind="CoreGenericRepository", branch=branch)
        repository_ids = {repository.id for repository in repositories}
        assert repository_ids
        deadline = Deadline(f"repository checks on {branch} to complete")
        while True:
            validators = await infrahub_client.filters(kind="CoreRepositoryValidator", proposed_change__ids=[change.id])
            completed = {validator.repository.id for validator in validators if validator.state.value == "completed"}
            if completed == repository_ids:
                break
            await deadline.tick()
        assert all(validator.conclusion.value == "success" for validator in validators)
        yield change, validators[0]


async def expect_merge_blocked(page: Page, reason: str) -> None:
    merge = page.get_by_role("button", name="Merge", exact=True)
    await expect(merge).to_be_disabled()
    # React Aria requires an earlier pointer interaction to open a tooltip on hover.
    await page.get_by_role("heading", level=1).hover()
    await merge.hover()
    await expect(page.get_by_role("tooltip", name=reason, exact=True)).to_be_visible()


async def test_merge_requires_discarding_or_applying_a_staged_schema_change(
    admin_page: Page, infrahub_client: InfrahubClient, change_with_validator: tuple[InfrahubNode, InfrahubNode]
) -> None:
    proposed_change, _ = change_with_validator
    branch = proposed_change.source_branch.value
    await admin_page.goto(f"/proposed-changes/{proposed_change.id}")
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()
    staged = await infrahub_client.schema.stage(
        branch=branch,
        schemas=[
            {
                "version": "1.0",
                "nodes": [{"name": "Asset", "namespace": "Staging", "attributes": [{"name": "name", "kind": "Text"}]}],
            }
        ],
    )
    assert staged.schema_change_id, staged.errors

    await expect_merge_blocked(
        page=admin_page, reason="Apply or discard the staged schema on the source branch before merging."
    )

    result = await infrahub_client.execute_graphql(
        query=DISCARD_STAGED_CHANGE, variables={"id": staged.schema_change_id}, branch_name=branch
    )
    assert result == {"SchemaChangeStagedDiscard": {"ok": True}}
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()


async def test_merge_requires_a_successful_validator(
    admin_page: Page, change_with_validator: tuple[InfrahubNode, InfrahubNode]
) -> None:
    proposed_change, validator = change_with_validator
    await admin_page.goto(f"/proposed-changes/{proposed_change.id}")
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()

    validator.state.value = "in_progress"
    validator.conclusion.value = "unknown"
    await validator.save()
    await expect_merge_blocked(page=admin_page, reason="Wait for checks to finish before merging.")

    validator.state.value = "completed"
    validator.conclusion.value = "failure"
    await validator.save()
    await expect_merge_blocked(page=admin_page, reason="Resolve failed checks before merging.")

    validator.conclusion.value = "success"
    await validator.save()
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()
