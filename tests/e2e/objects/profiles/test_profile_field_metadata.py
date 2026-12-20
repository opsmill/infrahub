"""Owners of a field in the profile and object template forms.

A field of a profile or an object template form has two groups of owners and
sources: the field's own, and the ones given to that field of the objects.
These tests set both in a profile create form and check that each is saved in
its own place, clear the given owners in the edit form, and set a field's own
owners in an object template edit form. The owner options come from the rbac
slice, and the Regular_Patch_Panel template from the patch template slice.
Each test runs on a throwaway branch.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import PatchTemplateHandle, ProfilesGroupsHandle, RbacHandle
    from helpers import BranchAPI
    from playwright.async_api import Locator, Page


async def pick_option(page: Page, picker: Locator, option: str) -> None:
    await picker.click()
    search = page.get_by_placeholder("Search...")
    await search.fill(option)
    await page.get_by_role("option", name=option, exact=True).click()
    await search.press("Escape")
    await search.press("Escape")


class TestProfileFieldMetadata:
    @pytest.fixture
    async def branch(
        self,
        branch_api: BranchAPI,
        data_rbac: RbacHandle,
        data_profiles_groups: ProfilesGroupsHandle,
        data_patch_template: PatchTemplateHandle,
    ) -> AsyncGenerator[str]:
        name = generate_random_branch_name("profile-field-metadata")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_owners_of_a_profile_field_are_saved_apart_from_the_owners_it_gives(
        self, admin_page: Page, branch: str
    ) -> None:
        await admin_page.goto(f"/objects/CoreProfile?branch={branch}")
        await expect(admin_page.get_by_role("link", name="upstream_profile")).to_be_visible()

        await admin_page.get_by_test_id("create-object-button").click()
        await admin_page.get_by_label("Select an object type").click()
        await admin_page.get_by_role("option", name="Tag Builtin").click()

        sheet = admin_page.get_by_label("sheet")
        await sheet.get_by_label("Profile Name *").fill("owned-profile")
        await sheet.get_by_label("Description", exact=True).fill("Owned by architecture")

        description_metadata = sheet.get_by_test_id("field-metadata-description")
        profile_owners = sheet.get_by_role("button", name="Profile owners", exact=True)
        target_owners = sheet.get_by_role("button", name="Target owners", exact=True)
        await description_metadata.click()
        await pick_option(admin_page, profile_owners, "Architecture Team")
        await expect(profile_owners).to_contain_text("Architecture Team")
        await pick_option(admin_page, target_owners, "Operations Team")
        await expect(target_owners).to_contain_text("Operations Team")

        await sheet.get_by_role("button", name="Save").click()
        await expect(
            admin_page.locator('[id^="alert-success-BuiltinTag-created"]').get_by_text("BuiltinTag created")
        ).to_be_visible()

        await admin_page.get_by_role("link", name="owned-profile").click()
        description_row = admin_page.get_by_text("DescriptionOwned by architecture")
        await description_row.get_by_role("button", name="View metadata").click()
        metadata_tooltip = admin_page.get_by_test_id("metadata-tooltip")
        await expect(metadata_tooltip).to_contain_text("Architecture Team")
        await expect(metadata_tooltip).not_to_contain_text("Operations Team")
        await metadata_tooltip.press("Escape")

        await admin_page.get_by_test_id("edit-button").click()
        await expect(description_metadata).to_have_accessible_description(
            "Description. Profile: 1 owner. Target: 1 owner"
        )
        await description_metadata.click()
        await expect(profile_owners).to_contain_text("Architecture Team")
        await expect(target_owners).to_contain_text("Operations Team")

        await target_owners.click()
        await admin_page.get_by_role("option", name="Same owner as object", exact=True).click()
        await admin_page.get_by_placeholder("Search...").press("Escape")
        await expect(target_owners).to_contain_text("Same owner as object")
        await sheet.get_by_role("button", name="Save").click()
        await expect(sheet).to_be_hidden()

        await admin_page.get_by_test_id("edit-button").click()
        await expect(description_metadata).to_have_accessible_description(
            "Description. Profile: 1 owner. Target: same owner as object"
        )

    async def test_owners_of_a_template_field_are_saved_in_the_edit_form(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/CoreObjectTemplate?branch={branch}")
        await admin_page.get_by_role("link", name="Regular_Patch_Panel", exact=True).click()
        await admin_page.get_by_test_id("edit-button").click()

        sheet = admin_page.get_by_label("sheet")
        description_metadata = sheet.get_by_test_id("field-metadata-description")
        await expect(description_metadata).to_have_accessible_description(
            "Description. Template: same owner as template. Target: same owner as object"
        )
        await description_metadata.click()
        template_owners = sheet.get_by_role("button", name="Template owners", exact=True)
        await pick_option(admin_page, template_owners, "Architecture Team")
        await expect(template_owners).to_contain_text("Architecture Team")

        await sheet.get_by_role("button", name="Save").click()
        await expect(sheet).to_be_hidden()

        await admin_page.get_by_test_id("edit-button").click()
        await expect(description_metadata).to_have_accessible_description(
            "Description. Template: 1 owner. Target: same owner as object"
        )
