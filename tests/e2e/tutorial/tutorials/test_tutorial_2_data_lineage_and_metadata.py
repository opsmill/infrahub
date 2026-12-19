"""Port of tutorials/tutorial-2_data-lineage-and-metadata.spec.ts.

Explore and update object metadata (make a device's Description owned by the
Admin account) as a read-write user. Operates on the demo device
atl1-core2, so it needs data_sites; uses the read-write role.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from helpers import save_screenshot_for_docs
from playwright.async_api import expect

if TYPE_CHECKING:
    from data.handles import SitesHandle
    from playwright.async_api import Page


class TestTutorial2Metadata:
    async def test_explore_and_update_object_metadata(self, read_write_page: Page, data_sites: SitesHandle) -> None:
        # go to the detailed page of a device
        await read_write_page.goto("/objects/InfraDevice")
        await read_write_page.get_by_role("link", name="atl1-core2").click()

        # explore Description attribute metadata
        await expect(read_write_page.get_by_text("Siteatl1")).to_be_visible()
        await read_write_page.get_by_text("Description-").get_by_role("button", name="View metadata").click()
        await expect(
            read_write_page.get_by_test_id("metadata-tooltip").get_by_text("Source", exact=True)
        ).to_be_visible()
        await save_screenshot_for_docs(read_write_page, "tutorial_4_metadata")

        # update the Description attribute to make the Admin account its owner
        metadata_tooltip = read_write_page.get_by_test_id("metadata-tooltip")
        await metadata_tooltip.get_by_role("button", name="Edit metadata").click()
        await metadata_tooltip.get_by_role("button", name=re.compile(r"Owners")).click()
        await read_write_page.get_by_role("searchbox", name="Search").fill("Admin")
        await read_write_page.get_by_role("option", name="Admin", exact=True).click()
        # The first Escape clears the search, the second closes the list
        await read_write_page.get_by_role("searchbox", name="Search").press("Escape")
        await read_write_page.get_by_role("searchbox", name="Search").press("Escape")
        await save_screenshot_for_docs(read_write_page, "tutorial_4_metadata_edit")
        await metadata_tooltip.get_by_role("button", name="Save").click()

        await expect(read_write_page.get_by_text("Metadata updated")).to_be_visible()

        # the popover stays open and shows the saved owner
        await expect(metadata_tooltip.get_by_role("button", name="Edit metadata")).to_be_visible()
        await expect(metadata_tooltip).to_contain_text("Admin")
