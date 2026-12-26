from __future__ import annotations

from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.node import InfrahubNode
    from playwright.async_api import Page

pytestmark = pytest.mark.shard_foundation

DISCARD_STAGED_CHANGE = """
mutation Discard($id: String!) {
    SchemaChangeStagedDiscard(schema_change_id: $id) { ok }
}
"""


@pytest.fixture
async def proposed_change(infrahub_client: InfrahubClient) -> AsyncGenerator[InfrahubNode]:
    branch = generate_random_branch_name("pc-merge")
    async with AsyncExitStack() as cleanup:
        await infrahub_client.branch.create(branch_name=branch, sync_with_git=False)
        cleanup.push_async_callback(infrahub_client.branch.delete, branch_name=branch)
        change = await infrahub_client.create(
            kind="CoreProposedChange", name=branch, source_branch=branch, destination_branch="main"
        )
        await change.save()
        cleanup.push_async_callback(change.delete)
        yield change


async def expect_merge_blocked(page: Page, reason: str) -> None:
    merge = page.get_by_role("button", name="Merge", exact=True)
    await expect(merge).to_be_disabled()
    # React Aria requires an earlier pointer interaction to open a tooltip on hover.
    await page.get_by_role("heading", level=1).hover()
    await merge.hover()
    await expect(page.get_by_role("tooltip", name=reason, exact=True)).to_be_visible()


async def test_merge_requires_discarding_or_applying_a_staged_schema_change(
    admin_page: Page, infrahub_client: InfrahubClient, proposed_change: InfrahubNode
) -> None:
    branch = proposed_change.source_branch.value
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

    await admin_page.goto(f"/proposed-changes/{proposed_change.id}")
    await expect_merge_blocked(page=admin_page, reason="Apply or discard the staged schema change before merging.")

    result = await infrahub_client.execute_graphql(
        query=DISCARD_STAGED_CHANGE, variables={"id": staged.schema_change_id}, branch_name=branch
    )
    assert result == {"SchemaChangeStagedDiscard": {"ok": True}}
    await admin_page.reload()
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()


async def test_merge_requires_a_successful_validator(
    admin_page: Page, infrahub_client: InfrahubClient, proposed_change: InfrahubNode
) -> None:
    validator = await infrahub_client.create(
        kind="CoreSchemaValidator", proposed_change=proposed_change.id, label="Schema Integrity", state="in_progress"
    )
    await validator.save()
    await admin_page.goto(f"/proposed-changes/{proposed_change.id}")
    await expect_merge_blocked(page=admin_page, reason="Wait for checks to finish before merging.")

    validator.state.value = "completed"
    validator.conclusion.value = "failure"
    await validator.save()
    await admin_page.reload()
    await expect_merge_blocked(page=admin_page, reason="Resolve failed checks before merging.")

    validator.conclusion.value = "success"
    await validator.save()
    await admin_page.reload()
    await expect(admin_page.get_by_role("button", name="Merge", exact=True)).to_be_enabled()
