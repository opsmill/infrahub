"""Checks section of the node Actions menu.

A node's Actions menu lists the targeted check definitions whose target group holds nodes of the
node's kind, runs one for that node only, disables it for a node outside the target group, and
hides the section where the user may not run a check. The demo-edge repository supplies
`check_device`, which targets the `core_router` group (the core routers), and the global
`backbone_link_redundancy`, which never appears in the menu. Checks run only on throwaway branches.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from constants import (
    BACKBONE_LINK_REDUNDANCY_DEFINITION,
    CHECK_DEVICE_DEFINITION,
    CHECK_DEVICE_TARGET_GROUP,
    UPSTREAM_INTERFACES_GENERATOR,
    UPSTREAM_INTERFACES_GROUP,
)
from helpers import (
    generate_random_branch_name,
    get_check_last_runs,
    get_group_member_ids,
    open_actions_menu,
    read_task_id,
    wait_for_new_runs,
    wait_for_task_end,
    wait_for_two_frames,
)
from playwright.async_api import expect

pytestmark = pytest.mark.shard_branches_repo

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page, Request

MEMBER_DEVICE = "atl1-core1"
NON_MEMBER_DEVICE = "atl1-edge1"
RUN_ITEM = f"Run {CHECK_DEVICE_DEFINITION}"
GENERATOR_RUN_ITEM = f"Run {UPSTREAM_INTERFACES_GENERATOR}"
CHECK_DEFINITIONS_OPERATION = "GetCheckDefinitionsTargetingNode"


async def open_device(page: Page, client: InfrahubClient, name: str, branch: str) -> str:
    device = await client.get(kind="InfraDevice", name__value=name, branch=branch)
    await page.goto(f"/objects/InfraDevice/{device.id}?branch={branch}")
    return device.id


@pytest.mark.usefixtures("check_device_instances")
class TestObjectDetailsChecks:
    @pytest.fixture
    async def branch(self, branch_api: BranchAPI) -> AsyncGenerator[str]:
        name = generate_random_branch_name("node-checks")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_run_check_from_member_page(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        member_ids = await get_group_member_ids(infrahub_client, CHECK_DEVICE_TARGET_GROUP, branch)
        before = await get_check_last_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch)
        device_id = await open_device(admin_page, infrahub_client, MEMBER_DEVICE, branch)
        other_ids = set(member_ids.values()) - {device_id}
        assert other_ids, f"The group {CHECK_DEVICE_TARGET_GROUP} has no member other than {MEMBER_DEVICE} on {branch}"
        await open_actions_menu(admin_page)

        await expect(admin_page.get_by_role("menu").get_by_text("Checks", exact=True)).to_be_visible()
        run_item = admin_page.get_by_role("menuitem", name=RUN_ITEM)
        await run_item.hover()
        await expect(admin_page.get_by_role("tooltip")).to_have_text(
            f"Runs {CHECK_DEVICE_DEFINITION} for {MEMBER_DEVICE} only, not for every member of {CHECK_DEVICE_TARGET_GROUP}"
        )
        await run_item.click()

        await expect(
            admin_page.get_by_text(f"Check {CHECK_DEVICE_DEFINITION} started for {MEMBER_DEVICE}.")
        ).to_be_visible()
        task_id = await read_task_id(admin_page.get_by_role("link", name="View task"))
        assert await wait_for_task_end(infrahub_client, task_id) == "COMPLETED"
        after = await wait_for_new_runs(infrahub_client, CHECK_DEVICE_DEFINITION, branch, before, (device_id,))
        assert {member_id: after.get(member_id) for member_id in other_ids} == {
            member_id: before.get(member_id) for member_id in other_ids
        }

    async def test_item_disabled_for_non_member(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        await open_device(admin_page, infrahub_client, NON_MEMBER_DEVICE, branch)
        await open_actions_menu(admin_page)

        run_item = admin_page.get_by_role("menuitem", name=RUN_ITEM)
        await expect(run_item).to_have_attribute("aria-disabled", "true")
        await run_item.hover()
        await expect(admin_page.get_by_role("tooltip")).to_have_text(
            f"{NON_MEMBER_DEVICE} is not a member of the target group {CHECK_DEVICE_TARGET_GROUP}"
        )
        await admin_page.keyboard.press("Escape")

    async def test_global_check_not_listed(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        await open_device(admin_page, infrahub_client, MEMBER_DEVICE, branch)
        await open_actions_menu(admin_page)

        await expect(admin_page.get_by_role("menuitem", name=RUN_ITEM)).to_be_visible()
        await expect(
            admin_page.get_by_role("menuitem", name=f"Run {BACKBONE_LINK_REDUNDANCY_DEFINITION}")
        ).to_have_count(0)

    async def test_section_hidden_for_read_only_account_while_generators_stay(
        self, read_only_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        device = await infrahub_client.get(kind="InfraDevice", name__value=MEMBER_DEVICE, branch=branch)
        # The generator target groups hold no device, so the device joins one on this branch to show Generators.
        group = await infrahub_client.get(
            kind="CoreStandardGroup", name__value=UPSTREAM_INTERFACES_GROUP, branch=branch
        )
        await group.members.fetch()
        group.members.add(device.id)
        await group.save()
        check_definition_requests: list[Request] = []

        def record_check_definitions_request(request: Request) -> None:
            if "/graphql" in request.url and CHECK_DEFINITIONS_OPERATION in (request.post_data or ""):
                check_definition_requests.append(request)

        read_only_page.on("request", record_check_definitions_request)

        await open_device(read_only_page, infrahub_client, MEMBER_DEVICE, branch)
        await open_actions_menu(read_only_page, after_operation="getObjectPermissions_CoreCheckInstance")

        await expect(read_only_page.get_by_role("menuitem", name=GENERATOR_RUN_ITEM)).to_be_visible()
        # The section renders only from the definitions, which the menu requests once the permission allows it.
        await wait_for_two_frames(read_only_page)
        assert check_definition_requests == []
        await expect(read_only_page.get_by_role("menuitem", name=RUN_ITEM)).to_have_count(0)
        await expect(read_only_page.get_by_role("menu").get_by_text("Checks", exact=True)).to_have_count(0)
