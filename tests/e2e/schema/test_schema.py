"""Port of frontend/app/tests/e2e/schema/schema.spec.ts.

Schema visualizer: redirect from an object's Schema link, the help menu
(documentation / list-view link states), schema list filtering, the graph view,
and a NumberPool attribute. The viewer runs anonymously with the base schema loaded.
"""

from __future__ import annotations

import re
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name, save_screenshot_for_docs
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page


async def test_schema_menu_separates_staging_from_history(admin_page: Page, schema_base: None) -> None:
    await admin_page.goto("/")
    schema_menu = admin_page.get_by_role("button", name="Schema", exact=True)
    await schema_menu.click()
    await admin_page.get_by_role("menuitem", name="Staged Schema").click()
    await expect(admin_page.get_by_role("heading", name="Staged Schema", exact=True)).to_be_visible()
    await expect(admin_page.get_by_text("No staged schema", exact=True)).to_be_visible()

    await schema_menu.click()
    await admin_page.get_by_role("menuitem", name="Schema Migrations").click()
    await expect(admin_page.get_by_role("heading", name="Schema Migrations", exact=True)).to_be_visible()
    await expect(admin_page.get_by_role("complementary", name="Schema change history of main")).to_be_visible()


async def test_apply_staged_schema_and_inspect_revision(admin_page: Page, infrahub_client: InfrahubClient) -> None:
    branch = generate_random_branch_name("stage-")
    async with AsyncExitStack() as cleanup:
        await infrahub_client.branch.create(branch_name=branch, sync_with_git=False)
        cleanup.push_async_callback(infrahub_client.branch.delete, branch_name=branch)
        node = {"namespace": "Inventory", "name": "Asset", "attributes": [{"name": "serial_number", "kind": "Text"}]}
        staged = await infrahub_client.schema.stage(schemas=[{"version": "1.0", "nodes": [node]}], branch=branch)
        assert staged.schema_change_id, staged.errors

        await admin_page.goto(f"/staged-schema?branch={branch}")
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()
        await admin_page.get_by_role("button", name="Apply to the branch").click()
        await admin_page.get_by_role("dialog").get_by_role("button", name="Apply", exact=True).click()
        await expect(admin_page.get_by_text("No staged schema", exact=True)).to_be_visible()

        await admin_page.get_by_role("button", name="Schema", exact=True).click()
        await admin_page.get_by_role("menuitem", name="Schema Migrations").click()
        details = admin_page.get_by_role("article")
        await details.get_by_role("button", name=re.compile(r"Add the kind InventoryAsset")).click()
        await expect(details.get_by_role("region", name="Schema diff")).to_contain_text("serial_number")


class TestSchemaVisualizer:
    async def test_redirect_to_schema_page_via_object_help_menu(self, page: Page, schema_base: None) -> None:
        await page.goto("/objects/InfraInterface")
        await page.get_by_role("link", name="Schema").click()
        await expect(page.get_by_test_id("schema-viewer")).to_be_visible()
        await expect(page.get_by_text("KindInfraInterface")).to_be_visible()
        await expect(page).to_have_url(re.compile(r"\/schema\?kind=InfraInterface"))

    async def test_display_help_menu_correctly(self, page: Page, schema_base: None) -> None:
        await page.goto("/schema")

        # open schema viewer
        await page.get_by_text("CoreGraphQL Query", exact=True).click()
        await expect(page.get_by_test_id("schema-viewer")).to_be_visible()

        # open help menu
        await page.get_by_test_id("schema-help-menu-trigger").click()
        await expect(page.get_by_test_id("schema-help-menu-content")).to_be_visible()

        # help menu with documentation and list view link
        await expect(page.get_by_role("menuitem", name="Documentation")).to_be_enabled()
        await expect(page.get_by_role("menuitem", name="Open list view")).to_be_enabled()

        # close menu when pressing Esc
        await page.locator("body").press("Escape")
        await expect(page.get_by_test_id("schema-help-menu-content")).not_to_be_visible()

        # help menu for a schema without documentation and no list view link
        await page.get_by_text("CoreArtifact Validator", exact=True).click()
        await page.get_by_test_id("schema-help-menu-trigger").click()
        await expect(page.get_by_role("menuitem", name="Documentation")).to_be_disabled()
        await expect(page.get_by_role("menuitem", name="Open list view")).to_be_disabled()
        await page.locator("body").press("Escape")

        # help menu for a schema without documentation, but with list view link
        await page.get_by_text("BuiltinTag", exact=True).click()
        await page.get_by_test_id("schema-help-menu-trigger").click()
        await expect(page.get_by_role("menuitem", name="Documentation")).to_be_disabled()
        await expect(page.get_by_role("menuitem", name="Open list view")).to_be_enabled()

    async def test_filter_schema_list(self, page: Page, schema_base: None) -> None:
        await page.goto("/schema")
        await expect(page.get_by_role("heading", name="Core Account Node")).to_be_visible()

        await page.get_by_placeholder("Search schema").fill("tag")
        await expect(page.get_by_role("heading", name="Builtin Tag Node")).to_be_visible()
        await expect(page.get_by_role("heading", name="Core Account Node")).not_to_be_visible()

    async def test_navigate_to_schema_graph_view(self, page: Page, schema_base: None) -> None:
        await page.goto("/schema")
        await expect(page.get_by_role("heading", name="Core Account Node")).to_be_visible()
        await page.get_by_role("heading", name="Core Account Node").click()
        await page.get_by_role("link", name="View in graph").click()
        await expect(page).to_have_url(re.compile(r"\/schema\/graph\?highlight=CoreAccount"))
        await expect(page.get_by_text("Schema Overview")).to_be_visible()

    async def test_view_schema_attribute_kind_numberpool(self, page: Page, schema_base: None) -> None:
        await page.goto("/schema")
        await page.get_by_placeholder("Search schema").fill("InfraBackBoneService")
        await page.get_by_text("InfraBackbone Service").click()
        await page.get_by_role("tab", name="Attributes").click()
        await page.get_by_text("Service Identifier NumberPool").click()
        await page.get_by_text("Parameters").click()
        await save_screenshot_for_docs(page, "schema_numberpool")
