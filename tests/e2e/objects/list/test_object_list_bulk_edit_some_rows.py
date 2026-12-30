"""Port of frontend/app/tests/e2e/objects/list/object-list-bulk-edit-some-rows.spec.ts.

/objects/:objectKind - Bulk edit some rows: select three InfraDevice rows and
apply a single set of changes (site, description, type, status, role, loopback
pool) to all of them at once, and set the owner of every selected device at once.
Runs as Admin on a throwaway branch cut from main, hence the data_sites dependency
(the first 3 device rows atl1-core1/core2/edge1, the den1 site option, and —
transitively — the "Loopbacks pool" and the "Architecture Team" owner option).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name, select_pool
from playwright.async_api import expect

pytestmark = pytest.mark.shard_sites_b

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import SitesHandle
    from helpers import BranchAPI
    from playwright.async_api import Page


class TestBulkEditSomeRows:
    @pytest.fixture
    async def branch(
        self,
        branch_api: BranchAPI,
        data_sites: SitesHandle,
    ) -> AsyncGenerator[str]:
        name = generate_random_branch_name("bulk-edit-some-rows")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_should_be_able_to_update_multiple_objects_at_once(self, admin_page: Page, branch: str) -> None:
        # navigate to objects page and select items
        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_test_id("identifier-cell").nth(0).locator("label").click()
        await admin_page.get_by_test_id("identifier-cell").nth(1).locator("label").click()
        await admin_page.get_by_test_id("identifier-cell").nth(2).locator("label").click()
        await admin_page.get_by_test_id("object-table-toolbar").get_by_role("button", name="Edit").click()

        # verify bulk edit panel is displayed correctly
        await expect(admin_page.get_by_role("heading", name="objects selected for editing")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-core1Waiting for changes")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-core2Waiting for changes")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-edge1Waiting for changes")).to_be_visible()
        await expect(admin_page.get_by_role("heading", name="Set bulk changes")).to_be_visible()
        await expect(admin_page.get_by_label("Description")).to_be_visible()
        await expect(admin_page.get_by_label("Name")).to_be_hidden()
        await expect(admin_page.get_by_label("Member of groups")).to_be_hidden()
        await expect(admin_page.get_by_label("Edit").get_by_text("Description", exact=True)).to_be_visible()

        # make bulk changes
        await admin_page.get_by_label("Site").click()
        await admin_page.get_by_role("option", name="den1").click()
        await admin_page.get_by_label("Description").fill("test desc")
        await admin_page.get_by_label("Type").fill("test type")
        await admin_page.get_by_label("Status", exact=True).click()
        await admin_page.get_by_role("option", name="Drained Temporarily taken out").click()
        await admin_page.get_by_label("Role").click()
        await admin_page.get_by_role("option", name="Leaf Switch Top of Rack part").click()
        await select_pool(admin_page, "Loopbacks pool")
        await admin_page.get_by_role("button", name="Save").click()

        # verify changes were applied successfully
        await expect(admin_page.get_by_text("atl1-core1success")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-core2success")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-edge1success")).to_be_visible()
        await expect(admin_page.get_by_text("Drained").nth(0)).to_be_visible()
        await expect(admin_page.get_by_text("Drained").nth(1)).to_be_visible()
        await expect(admin_page.get_by_text("Drained").nth(2)).to_be_visible()

    async def test_should_create_a_platform_from_the_bulk_edit_form(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_test_id("identifier-cell").nth(0).locator("label").click()
        await admin_page.get_by_test_id("object-table-toolbar").get_by_role("button", name="Edit").click()

        platform_field = admin_page.get_by_role("combobox", name="Platform")
        await platform_field.click()
        await admin_page.get_by_role("button", name="+ Add new Platform").click()

        # click, unlike fill, fails when another layer covers the field, so it proves the create sheet is on top.
        new_object_form = admin_page.get_by_test_id("new-object-form")
        await new_object_form.get_by_label("Name").click()
        await new_object_form.get_by_label("Name").fill("bulk-edit-platform")
        await new_object_form.get_by_role("button", name="Save").click()

        await expect(platform_field).to_contain_text("bulk-edit-platform")

    async def test_owner_set_in_the_bulk_edit_form_is_saved_on_every_selected_object(
        self, admin_page: Page, branch: str
    ) -> None:
        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_test_id("identifier-cell").nth(0).locator("label").click()
        await admin_page.get_by_test_id("identifier-cell").nth(1).locator("label").click()
        await admin_page.get_by_test_id("object-table-toolbar").get_by_role("button", name="Edit").click()

        object_metadata = admin_page.get_by_test_id("object-metadata")
        await expect(object_metadata).to_have_accessible_description("Device metadata: owners left unchanged")
        await object_metadata.click()
        object_owners = admin_page.get_by_role("button", name="Owners", exact=True)
        await object_owners.click()
        owner_search = admin_page.get_by_placeholder("Search...")
        await owner_search.fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
        await owner_search.press("Escape")
        await owner_search.press("Escape")
        await expect(object_owners).to_contain_text("Architecture Team")
        await expect(
            admin_page.get_by_text("Saving stops the selected objects from inheriting owners for: Device metadata.")
        ).to_be_visible()

        await admin_page.get_by_role("button", name="Save").click()
        await expect(admin_page.get_by_text("atl1-core1success")).to_be_visible()
        await expect(admin_page.get_by_text("atl1-core2success")).to_be_visible()

        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_role("link", name="atl1-core2").click()
        await admin_page.get_by_role("button", name="View object metadata").click()
        await expect(admin_page.get_by_role("dialog")).to_contain_text("Architecture Team")
