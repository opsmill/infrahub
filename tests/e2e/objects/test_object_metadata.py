"""Port of frontend/app/tests/e2e/objects/object-metadata.spec.ts.

Object attribute metadata: open the metadata tooltip on a device attribute,
edit its owners in the popover (add an owner), and verify the change persists; that a read-only
(computed) attribute has no metadata edit button; and that the lock of a field
tells a read-only user why they cannot edit it. Operates
on the demo device atl1-core2 on main, hence the data_sites dependency (the
Architecture Team owner option comes via the transitive rbac slice). The source
runs directly on main without a branch.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.async_api import expect

pytestmark = pytest.mark.shard_sites_b

if TYPE_CHECKING:
    from data.handles import SitesHandle
    from playwright.async_api import Page


class TestObjectMetadata:
    async def test_contain_initial_values_and_update_them(self, admin_page: Page, data_sites: SitesHandle) -> None:
        await admin_page.goto("/objects/InfraDevice")

        # Access device details
        await admin_page.get_by_role("link", name="atl1-core2").click()

        # Acces type metadata
        type_row = admin_page.get_by_text("TypeMX204")
        await type_row.get_by_role("button", name="View metadata").click()
        metadata_tooltip = admin_page.get_by_test_id("metadata-tooltip")
        await metadata_tooltip.get_by_role("button", name="Edit metadata").click()

        # The type inherits its owners until it gets its own
        owners = metadata_tooltip.get_by_role("button", name=re.compile(r"Owners"))
        await expect(owners).to_contain_text("Inherit")

        # Select Architecture team
        await owners.click()
        await admin_page.get_by_role("searchbox", name="Search").fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
        # The first Escape clears the search, the second closes the list
        await admin_page.get_by_role("searchbox", name="Search").press("Escape")
        await admin_page.get_by_role("searchbox", name="Search").press("Escape")
        await expect(metadata_tooltip.get_by_role("grid", name="Owners")).to_contain_text("Architecture Team")

        # Save
        await metadata_tooltip.get_by_role("button", name="Save").click()

        # Verify the alert
        await expect(admin_page.get_by_text("Metadata updated")).to_be_visible()

        # Access all devices
        await admin_page.goto("/objects/InfraDevice")

        # Access device details
        await admin_page.get_by_role("link", name="atl1-core2").click()

        # The type now shows its own owner
        type_row_updated = admin_page.get_by_text("TypeMX204")
        await type_row_updated.get_by_role("button", name="View metadata").click()
        await expect(admin_page.get_by_test_id("metadata-tooltip")).to_contain_text("Architecture Team")

    async def test_read_only_attribute_should_not_have_metadata_edit_button(
        self, admin_page: Page, data_sites: SitesHandle
    ) -> None:
        await admin_page.goto("/objects/InfraDevice")
        await admin_page.get_by_role("link", name="atl1-core2").click()

        description_row = admin_page.get_by_text("Computed DescriptionMX204")
        await description_row.get_by_role("button", name="View metadata").click()
        await expect(admin_page.get_by_test_id("metadata-tooltip").get_by_text("Source", exact=True)).to_be_visible()
        await expect(admin_page.get_by_role("button", name="Edit metadata")).not_to_be_visible()

    async def test_lock_tells_a_read_only_user_why_a_field_cannot_be_edited(
        self, read_only_page: Page, data_sites: SitesHandle
    ) -> None:
        await read_only_page.goto("/objects/InfraDevice")
        await read_only_page.get_by_role("link", name="atl1-core2").click()

        await read_only_page.get_by_role("button", name="Why can't I edit Description?", exact=True).click()

        await expect(read_only_page.get_by_text("Read only", exact=True)).to_be_visible()
        await expect(read_only_page.get_by_text("You don't have permission to edit Description.")).to_be_visible()
