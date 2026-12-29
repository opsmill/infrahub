"""Port of frontend/app/tests/e2e/objects/object-metadata.spec.ts.

Object attribute metadata: open the metadata tooltip on a device attribute,
edit its owners in the popover (add an owner), and verify the change persists; that a read-only
(computed) attribute has no metadata edit button; and that the lock of a field
tells a read-only user why they cannot edit it; that an owner set on a
field in the edit form is saved and counted on the field when the form is
opened again; that an owner set on a field in the create form is saved
with the new tag; and that an owner set on the object in the edit form is
saved with the object. Operates on the demo device atl1-core2, hence the data_sites
dependency (the Architecture Team owner option comes via the transitive rbac
slice). The form tests run on a throwaway branch, the others
on main.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

pytestmark = pytest.mark.shard_sites_b

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import SitesHandle
    from helpers import BranchAPI
    from playwright.async_api import Page


class TestObjectMetadata:
    @pytest.fixture
    async def branch(
        self,
        branch_api: BranchAPI,
        data_sites: SitesHandle,
    ) -> AsyncGenerator[str]:
        name = generate_random_branch_name("object-metadata")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_contain_initial_values_and_update_them(self, admin_page: Page, data_sites: SitesHandle) -> None:
        await admin_page.goto("/objects/InfraDevice")

        # Access device details
        await admin_page.get_by_role("link", name="atl1-core2").click()

        # Acces type metadata
        type_row = admin_page.get_by_text("TypeMX204")
        await type_row.get_by_role("button", name="View metadata").click()
        metadata_tooltip = admin_page.get_by_test_id("metadata-tooltip")
        await metadata_tooltip.get_by_role("button", name="Edit metadata").click()

        owners = metadata_tooltip.get_by_role("button", name=re.compile(r"Owners"))
        await expect(owners).to_contain_text("Inherit")

        # Select Architecture team
        await owners.click()
        await admin_page.get_by_role("searchbox", name="Search").fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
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

    async def test_owner_set_in_the_edit_form_is_saved_with_the_field(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_role("link", name="atl1-core2").click()
        await admin_page.get_by_test_id("edit-button").click()

        sheet = admin_page.get_by_label("sheet")
        description_metadata = sheet.get_by_test_id("field-metadata-description")
        await description_metadata.click()
        description_owners = sheet.get_by_role("button", name="Owners", exact=True)
        await description_owners.click()
        await admin_page.get_by_role("searchbox", name="Search").fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
        await admin_page.get_by_role("searchbox", name="Search").press("Escape")
        await admin_page.get_by_role("searchbox", name="Search").press("Escape")
        await expect(description_owners).to_contain_text("Architecture Team")

        await sheet.get_by_role("button", name="Save").click()
        await expect(sheet).to_be_hidden()

        await admin_page.get_by_test_id("edit-button").click()
        await expect(description_metadata).to_have_accessible_description("Description: 1 owner")

    async def test_owner_set_in_the_create_form_is_saved_with_the_field(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/BuiltinTag?branch={branch}")
        await admin_page.get_by_test_id("create-object-button").click()

        sheet = admin_page.get_by_label("sheet")
        await sheet.get_by_label("Name *").fill("owned-tag")
        await sheet.get_by_label("Description", exact=True).fill("Owned by architecture")
        await sheet.get_by_test_id("field-metadata-description").click()
        description_owners = sheet.get_by_role("button", name="Owners", exact=True)
        await description_owners.click()
        owner_search = admin_page.get_by_placeholder("Search...")
        await owner_search.fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
        await owner_search.press("Escape")
        await owner_search.press("Escape")
        await expect(description_owners).to_contain_text("Architecture Team")

        await sheet.get_by_role("button", name="Save").click()
        await expect(admin_page.get_by_text("Tag created")).to_be_visible()

        await admin_page.get_by_role("link", name="owned-tag").click()
        description_row = admin_page.get_by_text("DescriptionOwned by architecture")
        await description_row.get_by_role("button", name="View metadata").click()
        await expect(admin_page.get_by_test_id("metadata-tooltip")).to_contain_text("Architecture Team")

    async def test_owner_set_on_the_object_in_the_edit_form_is_saved(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/InfraDevice?branch={branch}")
        await admin_page.get_by_role("link", name="atl1-core2").click()
        await admin_page.get_by_test_id("edit-button").click()

        sheet = admin_page.get_by_label("sheet")
        await sheet.get_by_test_id("object-metadata").click()
        object_owners = sheet.get_by_role("button", name="Owners", exact=True)
        await object_owners.click()
        owner_search = admin_page.get_by_placeholder("Search...")
        await owner_search.fill("Architecture Team")
        await admin_page.get_by_role("option", name="Architecture Team").click()
        await owner_search.press("Escape")
        await owner_search.press("Escape")
        await expect(object_owners).to_contain_text("Architecture Team")

        await sheet.get_by_role("button", name="Save").click()
        await expect(sheet).to_be_hidden()

        await admin_page.get_by_role("button", name="View object metadata").click()
        await expect(admin_page.get_by_role("dialog")).to_contain_text("Architecture Team")
