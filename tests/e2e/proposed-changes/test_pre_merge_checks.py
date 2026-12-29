from __future__ import annotations

from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from helpers import Deadline, generate_random_branch_name
from playwright.async_api import expect

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

pytestmark = pytest.mark.shard_foundation


async def test_run_all_replaces_the_pre_merge_result_on_an_empty_branch(
    admin_page: Page, infrahub_client: InfrahubClient
) -> None:
    branch = generate_random_branch_name("pre-merge-")
    async with AsyncExitStack() as cleanup:
        await infrahub_client.branch.create(branch_name=branch, sync_with_git=False)
        cleanup.push_async_callback(infrahub_client.branch.delete, branch_name=branch)
        pc = await infrahub_client.create(
            kind="CoreProposedChange", name=branch, source_branch=branch, destination_branch="main", state="open"
        )
        await pc.save()
        cleanup.push_async_callback(pc.delete)

        async def completed_result(previous_id: str | None = None) -> str:
            deadline = Deadline("a new completed pre-merge result")
            while True:
                data = await infrahub_client.execute_graphql(
                    query="query { InfrahubSchemaChangeBeforeMergeResult { id status error } }", branch_name=branch
                )
                result = data["InfrahubSchemaChangeBeforeMergeResult"]
                if result and result["id"] != previous_id:
                    assert result["status"] != "FAILED", result["error"]
                    if result["status"] == "DONE":
                        return result["id"]
                await deadline.tick()

        previous = await completed_result()
        await admin_page.goto(f"/proposed-changes/{pc.id}/checks")
        await admin_page.get_by_role("button", name="Pre-merge schema checks Passes").click()
        summary = admin_page.get_by_role("region", name="Pre-merge schema checks")
        await expect(summary).to_contain_text("The merge into main would pass")
        await admin_page.get_by_role("button", name="Run all checks again").click()
        await completed_result(previous)
        await expect(summary).to_contain_text("The merge into main would pass")
        await summary.get_by_role("link", name="Schema Migrations").click()
        await expect(admin_page.get_by_role("region", name="Merge into main")).to_contain_text(
            "The merge into main would pass"
        )
