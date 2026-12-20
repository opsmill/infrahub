"""Owners and sources that a profile or an object template gives, on its details page.

The details page of a profile or an object template shows the owners and the
sources given to each target object above the fields, and the ones given to one
field under the value of that field. These tests set them through the API on a
throwaway branch and read them on the details page. The owners and the source
come from the rbac slice, and the Regular_Patch_Panel template from the patch
template slice.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING, Any

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import PatchTemplateHandle, RbacHandle
    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

OPERATIONS_TEAM = {"kind": "CoreAccountGroup", "hfid": ["Operations Team"]}
ARCHITECTURE_TEAM = {"kind": "CoreAccountGroup", "hfid": ["Architecture Team"]}
CRM_SYNCHRONIZATION = {"kind": "CoreAccount", "hfid": ["crm-sync"]}

CREATE_TAG_PROFILE = """
mutation($name: String!, $metadata: NodeMetadataInput) {
  ProfileBuiltinTagCreate(
    data: { profile_name: { value: $name }, description: { value: "Tags of the edge" }, node_metadata: $metadata }
  ) {
    object { id }
  }
}
"""

UPDATE_PATCH_PANEL_TEMPLATE = """
mutation($metadata: NodeMetadataInput) {
  TemplateInfraPatchPanelUpdate(data: { hfid: ["Regular_Patch_Panel"], node_metadata: $metadata }) {
    ok
  }
}
"""


class TestProfileDetailsMetadata:
    @pytest.fixture
    async def branch(
        self, branch_api: BranchAPI, data_rbac: RbacHandle, data_patch_template: PatchTemplateHandle
    ) -> AsyncGenerator[str]:
        name = generate_random_branch_name("profile-details-metadata")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    @staticmethod
    async def create_tag_profile(
        client: InfrahubClient, branch: str, name: str, metadata: dict[str, Any] | None
    ) -> str:
        response = await client.execute_graphql(
            query=CREATE_TAG_PROFILE, variables={"name": name, "metadata": metadata}, branch_name=branch
        )
        return response["ProfileBuiltinTagCreate"]["object"]["id"]

    async def test_profile_shows_the_owners_and_sources_it_gives(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        profile_id = await self.create_tag_profile(
            client=infrahub_client,
            branch=branch,
            name="giving-profile",
            metadata={
                "target_owners": [OPERATIONS_TEAM],
                "target_sources": [CRM_SYNCHRONIZATION],
                "target_field_owners": [{"field": "description", "owners": [ARCHITECTURE_TEAM]}],
            },
        )

        await admin_page.goto(f"/objects/ProfileBuiltinTag/{profile_id}?branch={branch}")
        details = admin_page.get_by_test_id("object-details")

        # What each target object gets
        target_object = details.get_by_role("button", name="Target object Owner 1 Source 1", exact=True)
        await target_object.click()
        await expect(details.get_by_role("link", name="Operations Team", exact=True)).to_be_visible()
        await expect(details.get_by_role("link", name="CRM Synchronization", exact=True)).to_be_visible()
        await target_object.click()
        await expect(details.get_by_role("link", name="Operations Team", exact=True)).to_be_hidden()

        # What the description of each target object gets
        description = details.get_by_role(
            "button", name="Description, given to target objects: Owner 1 Source 0", exact=True
        )
        await description.click()
        await expect(details.get_by_role("link", name="Architecture Team", exact=True)).to_be_visible()

    async def test_profile_that_gives_nothing_shows_inherited_owners_and_no_source(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        profile_id = await self.create_tag_profile(
            client=infrahub_client, branch=branch, name="plain-profile", metadata=None
        )

        await admin_page.goto(f"/objects/ProfileBuiltinTag/{profile_id}?branch={branch}")
        details = admin_page.get_by_test_id("object-details")

        target_object = details.get_by_role("button", name="Target object Owner inherited Source 0", exact=True)
        await target_object.click()
        await expect(details.get_by_text("Inherited: each target object keeps its own", exact=True)).to_be_visible()
        await expect(
            details.get_by_role(
                "button", name="Description, given to target objects: Owner inherited Source 0", exact=True
            )
        ).to_be_visible()
        await expect(details.get_by_role("button", name=re.compile(r"^Profile Name, given"))).to_have_count(0)

    async def test_profile_field_that_gives_no_owner_shows_zero_owner(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        profile_id = await self.create_tag_profile(
            client=infrahub_client,
            branch=branch,
            name="no-owner-profile",
            metadata={"target_field_owners": [{"field": "description", "owners": []}]},
        )

        await admin_page.goto(f"/objects/ProfileBuiltinTag/{profile_id}?branch={branch}")
        details = admin_page.get_by_test_id("object-details")

        description = details.get_by_role(
            "button", name="Description, given to target objects: Owner 0 Source 0", exact=True
        )
        await description.click()
        await expect(description).to_have_attribute("aria-expanded", "true")
        await expect(
            details.get_by_role("definition").filter(has_text=re.compile(r"^None$"), visible=True)
        ).to_have_count(2)

    async def test_template_shows_the_owners_and_sources_it_gives(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        await infrahub_client.execute_graphql(
            query=UPDATE_PATCH_PANEL_TEMPLATE,
            variables={
                "metadata": {
                    "target_owners": [OPERATIONS_TEAM, ARCHITECTURE_TEAM],
                    "target_field_sources": [{"field": "description", "sources": [CRM_SYNCHRONIZATION]}],
                }
            },
            branch_name=branch,
        )

        await admin_page.goto(f"/objects/CoreObjectTemplate?branch={branch}")
        await admin_page.get_by_role("link", name="Regular_Patch_Panel", exact=True).click()
        details = admin_page.get_by_test_id("object-details")

        target_object = details.get_by_role("button", name="Target object Owners 2 Source 0", exact=True)
        await target_object.click()
        await expect(details.get_by_role("link", name="Operations Team", exact=True)).to_be_visible()
        await expect(details.get_by_role("link", name="Architecture Team", exact=True)).to_be_visible()

        description = details.get_by_role(
            "button", name="Description, given to target objects: Owner inherited Source 1", exact=True
        )
        await description.click()
        await expect(
            details.get_by_text("Inherited: same as target object", exact=True).filter(visible=True)
        ).to_have_count(1)
        await expect(details.get_by_role("link", name="CRM Synchronization", exact=True)).to_be_visible()
