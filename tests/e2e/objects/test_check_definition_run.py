"""Run button of a check definition's page.

A targeted check definition runs for every member of its target group or for the members the user
selects; a global check runs at once; an account that may not create check instances sees the
button disabled with the reason. The demo-edge repository supplies `check_device`, which targets
the `core_router` group, and the global `backbone_link_redundancy`. Each run happens on a throwaway
branch and is proven by the `last_run_at` of the check instances, compared before and after the run.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from constants import CHECK_DEVICE_DEFINITION, CHECK_DEVICE_TARGET_GROUP
from helpers import Deadline, generate_random_branch_name, get_check_last_runs, get_group_member_ids
from playwright.async_api import expect

pytestmark = pytest.mark.shard_branches_repo

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Collection

    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

GLOBAL_CHECK_DEFINITION = "backbone_link_redundancy"
SELECTED_MEMBERS = ("atl1-core1", "ord1-core1")


async def open_check_definition(page: Page, client: InfrahubClient, name: str, branch: str) -> None:
    definition = await client.get(kind="CoreCheckDefinition", name__value=name, branch=branch)
    await page.goto(f"/objects/CoreCheckDefinition/{definition.id}?branch={branch}")


async def wait_for_new_runs(
    client: InfrahubClient,
    definition_name: str,
    branch: str,
    before: dict[str | None, str | None],
    keys: Collection[str | None],
) -> dict[str | None, str | None]:
    deadline = Deadline(f"a new run of {definition_name} for {sorted(map(str, keys))} on {branch}")
    while True:
        after = await get_check_last_runs(client, definition_name, branch)
        if all(after.get(key) and after.get(key) != before.get(key) for key in keys):
            return after
        await deadline.tick(pause=2)


@pytest.mark.usefixtures("check_device_instances")
class TestCheckDefinitionRun:
    @pytest.fixture
    async def branch(self, branch_api: BranchAPI) -> AsyncGenerator[str]:
        name = generate_random_branch_name("check-run")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_run_for_all_targets(self, admin_page: Page, infrahub_client: InfrahubClient, branch: str) -> None:
        member_ids = (await get_group_member_ids(infrahub_client, CHECK_DEVICE_TARGET_GROUP, branch)).values()
        before = await get_check_last_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch)
        await open_check_definition(admin_page, infrahub_client, CHECK_DEVICE_DEFINITION, branch)

        await admin_page.get_by_role("button", name="Run", exact=True).click()
        await admin_page.get_by_role("menuitem", name="All targets").click()

        await expect(admin_page.get_by_text(f"Check {CHECK_DEVICE_DEFINITION} started.")).to_be_visible()
        await expect(admin_page.get_by_role("link", name="View task details")).to_be_visible()
        await wait_for_new_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch, before, member_ids)

    async def test_run_for_selected_targets(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        member_ids = await get_group_member_ids(infrahub_client, CHECK_DEVICE_TARGET_GROUP, branch)
        selected_ids = {member_ids[name] for name in SELECTED_MEMBERS}
        before = await get_check_last_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch)
        await open_check_definition(admin_page, infrahub_client, CHECK_DEVICE_DEFINITION, branch)

        await admin_page.get_by_role("button", name="Run", exact=True).click()
        await admin_page.get_by_role("menuitem", name="Selected targets").click()
        for name in SELECTED_MEMBERS:
            await admin_page.get_by_placeholder("Search by value or UUID...").fill(name)
            await admin_page.get_by_role("option", name=name, exact=True).click()
        await admin_page.get_by_role("button", name="Run check").click()

        await expect(admin_page.get_by_text(f"Check {CHECK_DEVICE_DEFINITION} started.")).to_be_visible()
        after = await wait_for_new_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch, before, selected_ids)
        unselected_ids = set(member_ids.values()) - selected_ids
        assert {member_id: after.get(member_id) for member_id in unselected_ids} == {
            member_id: before.get(member_id) for member_id in unselected_ids
        }

    async def test_run_global_check_without_options(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        before = await get_check_last_runs(infrahub_client, GLOBAL_CHECK_DEFINITION, branch)
        await open_check_definition(admin_page, infrahub_client, GLOBAL_CHECK_DEFINITION, branch)

        await admin_page.get_by_role("button", name="Run", exact=True).click()

        await expect(admin_page.get_by_text(f"Check {GLOBAL_CHECK_DEFINITION} started.")).to_be_visible()
        await expect(admin_page.get_by_role("menuitem", name="All targets")).to_have_count(0)
        await wait_for_new_runs(infrahub_client, GLOBAL_CHECK_DEFINITION, branch, before, [None])

    async def test_run_disabled_for_read_only_account(
        self, read_only_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        await open_check_definition(read_only_page, infrahub_client, CHECK_DEVICE_DEFINITION, branch)

        run_button = read_only_page.get_by_role("button", name="Run", exact=True)
        await expect(run_button).to_be_disabled()
        # React Aria tooltips need a prior pointer interaction before hover triggers them.
        await read_only_page.locator("body").click(position={"x": 0, "y": 0})
        await run_button.hover()
        await expect(read_only_page.get_by_role("tooltip")).to_have_text(
            "You need permission to create and update Check Instance objects to run checks"
        )
