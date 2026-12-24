from __future__ import annotations

from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

pytestmark = pytest.mark.shard_foundation

DISCARD_STAGED_CHANGE = """
mutation Discard($id: String!) {
    SchemaChangeStagedDiscard(schema_change_id: $id) { ok }
}
"""


async def test_merge_requires_discarding_or_applying_a_staged_schema_change(
    admin_page: Page, infrahub_client: InfrahubClient
) -> None:
    branch = generate_random_branch_name("pc-stage")
    async with AsyncExitStack() as cleanup:
        await infrahub_client.branch.create(branch_name=branch, sync_with_git=False)
        cleanup.push_async_callback(infrahub_client.branch.delete, branch_name=branch)
        change = await infrahub_client.create(
            kind="CoreProposedChange", name=branch, source_branch=branch, destination_branch="main"
        )
        await change.save()
        cleanup.push_async_callback(change.delete)

        staged = await infrahub_client.schema.stage(
            branch=branch,
            schemas=[
                {
                    "version": "1.0",
                    "nodes": [
                        {"name": "Asset", "namespace": "Staging", "attributes": [{"name": "name", "kind": "Text"}]}
                    ],
                }
            ],
        )
        assert staged.schema_change_id, staged.errors

        await admin_page.goto(f"/proposed-changes/{change.id}")
        merge = admin_page.get_by_role("button", name="Merge", exact=True)
        await expect(merge).to_be_disabled()
        await merge.hover()
        await expect(admin_page.get_by_role("tooltip")).to_have_text(
            "Apply or discard the staged schema change before merging."
        )

        result = await infrahub_client.execute_graphql(
            query=DISCARD_STAGED_CHANGE, variables={"id": staged.schema_change_id}, branch_name=branch
        )
        assert result == {"SchemaChangeStagedDiscard": {"ok": True}}
        await admin_page.reload()
        await expect(merge).to_be_enabled()
