"""Generators section of the node Actions menu.

A node's Actions menu lists the generator definitions whose target group holds nodes of the node's
kind, runs one for that node only, disables it for a node outside the target group, and hides the
section where no generator applies or the user may not run one. The demo-edge repository supplies
the definitions; only `update_upstream_interfaces_description` has a populated target group
(`upstream_interfaces`, the edge routers' upstream L3 interfaces, Ethernet5 and Ethernet6).
Generators run only on throwaway branches so main keeps no generator instance.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from constants import UPSTREAM_INTERFACES_GENERATOR, UPSTREAM_INTERFACES_GROUP
from helpers import generate_random_branch_name, open_actions_menu, read_task_id, wait_for_task_end
from playwright.async_api import expect

pytestmark = pytest.mark.shard_branches_repo

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

DEVICE_NAME = "atl1-edge1"
MEMBER_INTERFACE = "Ethernet5"
NON_MEMBER_INTERFACE = "Ethernet7"
RUN_ITEM = f"Run {UPSTREAM_INTERFACES_GENERATOR}"


async def get_interface_id(client: InfrahubClient, name: str, branch: str) -> str:
    device = await client.get(kind="InfraDevice", name__value=DEVICE_NAME, branch=branch)
    interface = await client.get(kind="InfraInterfaceL3", device__ids=[device.id], name__value=name, branch=branch)
    return interface.id


async def expect_no_generators_section(page: Page) -> None:
    await expect(page.get_by_role("menuitem", name=RUN_ITEM)).to_have_count(0)
    await expect(page.get_by_role("menu").get_by_text("Generators", exact=True)).to_have_count(0)


@pytest.mark.usefixtures("demo_edge_repo")
class TestObjectDetailsGenerators:
    @pytest.fixture
    async def branch(self, branch_api: BranchAPI) -> AsyncGenerator[str]:
        name = generate_random_branch_name("node-generators")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_run_generator_from_member_page(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        interface_id = await get_interface_id(infrahub_client, MEMBER_INTERFACE, branch)
        await admin_page.goto(f"/objects/InfraInterfaceL3/{interface_id}?branch={branch}")

        await admin_page.get_by_test_id("object-details-menu").click()
        await admin_page.get_by_role("menuitem", name=RUN_ITEM).click()

        await expect(
            admin_page.get_by_text(f"Generator {UPSTREAM_INTERFACES_GENERATOR} started for {MEMBER_INTERFACE}.")
        ).to_be_visible()
        task_id = await read_task_id(admin_page.get_by_role("link", name="View task"))

        assert await wait_for_task_end(infrahub_client, task_id) == "COMPLETED"
        definition = await infrahub_client.get(
            kind="CoreGeneratorDefinition", name__value=UPSTREAM_INTERFACES_GENERATOR, branch=branch
        )
        instances = await infrahub_client.filters(
            kind="CoreGeneratorInstance", definition__ids=[definition.id], branch=branch
        )
        assert [instance.object.id for instance in instances] == [interface_id]

    async def test_member_item_tooltip_names_its_scope(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        interface_id = await get_interface_id(infrahub_client, MEMBER_INTERFACE, branch)
        await admin_page.goto(f"/objects/InfraInterfaceL3/{interface_id}?branch={branch}")
        await open_actions_menu(admin_page)

        await admin_page.get_by_role("menuitem", name=RUN_ITEM).hover()
        await expect(admin_page.get_by_role("tooltip")).to_have_text(
            f"Runs {UPSTREAM_INTERFACES_GENERATOR} for {MEMBER_INTERFACE} only, not for every member of {UPSTREAM_INTERFACES_GROUP}"
        )
        await admin_page.keyboard.press("Escape")

    async def test_section_hidden_for_untargeted_kind(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        site = await infrahub_client.get(kind="LocationSite", name__value="atl1", branch=branch)
        await admin_page.goto(f"/objects/LocationSite/{site.id}?branch={branch}")
        await open_actions_menu(admin_page, after_operation="GetTargetGroupKindCountsForCoreGeneratorDefinition")
        await expect_no_generators_section(admin_page)

    async def test_section_hidden_for_kind_of_an_empty_target_group(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        circuits = await infrahub_client.filters(kind="InfraCircuit", branch=branch, limit=1)
        await admin_page.goto(f"/objects/InfraCircuit/{circuits[0].id}?branch={branch}")
        await open_actions_menu(admin_page, after_operation="GetTargetGroupKindCountsForCoreGeneratorDefinition")
        await expect_no_generators_section(admin_page)

    async def test_section_hidden_without_edit_default_branch(
        self, read_only_page: Page, infrahub_client: InfrahubClient
    ) -> None:
        interface_id = await get_interface_id(infrahub_client, MEMBER_INTERFACE, "main")
        await read_only_page.goto(f"/objects/InfraInterfaceL3/{interface_id}")
        await open_actions_menu(read_only_page, after_operation="InfrahubGlobalPermissions")
        await expect_no_generators_section(read_only_page)

    async def test_section_shown_on_branch_without_edit_default_branch(
        self, read_only_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        interface_id = await get_interface_id(infrahub_client, MEMBER_INTERFACE, branch)
        await read_only_page.goto(f"/objects/InfraInterfaceL3/{interface_id}?branch={branch}")
        await open_actions_menu(read_only_page)
        run_item = read_only_page.get_by_role("menuitem", name=RUN_ITEM)
        await expect(run_item).to_be_visible()
        await expect(run_item).not_to_have_attribute("aria-disabled", "true")

    async def test_section_hidden_when_signed_out(self, page: Page, infrahub_client: InfrahubClient) -> None:
        interface_id = await get_interface_id(infrahub_client, MEMBER_INTERFACE, "main")
        await page.goto(f"/objects/InfraInterfaceL3/{interface_id}")
        await open_actions_menu(page)
        await expect_no_generators_section(page)

    async def test_item_disabled_until_node_joins_target_group(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        interface_id = await get_interface_id(infrahub_client, NON_MEMBER_INTERFACE, branch)
        await admin_page.goto(f"/objects/InfraInterfaceL3/{interface_id}?branch={branch}")
        await open_actions_menu(admin_page)

        run_item = admin_page.get_by_role("menuitem", name=RUN_ITEM)
        await expect(run_item).to_have_attribute("aria-disabled", "true")
        await run_item.hover()
        await expect(admin_page.get_by_role("tooltip")).to_have_text(
            f"{NON_MEMBER_INTERFACE} is not a member of the target group {UPSTREAM_INTERFACES_GROUP}"
        )
        await admin_page.keyboard.press("Escape")

        group = await infrahub_client.get(
            kind="CoreStandardGroup", name__value=UPSTREAM_INTERFACES_GROUP, branch=branch
        )
        await group.members.fetch()
        group.members.add(interface_id)
        await group.save()

        await admin_page.reload()
        await open_actions_menu(admin_page)
        await expect(run_item).to_be_visible()
        await expect(run_item).not_to_have_attribute("aria-disabled", "true")
