"""List filters on the owners and the sources of nodes and of their attributes.

The Filter menu of a list of nodes offers "Owners" and "Sources", and the filter of an attribute
offers the "owner is" and "source is" conditions, from the menu and from the column header. The
tests create three tags with the API on a throwaway branch, because the demo dataset gives no
owner to a node. The owners and sources are the account groups and the accounts of the rbac slice.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import RbacHandle
    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Locator, Page

OPERATIONS_TEAM = "Operations Team"
ENGINEERING_TEAM = "Engineering Team"
POP_BUILDER = "pop-builder"
CRM_SYNC = "CRM Synchronization"

OPERATIONS_TAG = "lineage-operations"
ENGINEERING_TAG = "lineage-engineering"
PLAIN_TAG = "lineage-plain"

# "Filter" alone also matches "Clear filters", which the list shows once it has a filter.
FILTER_BUTTON = re.compile(r"^Filter")

TAG_CREATE = """
mutation CreateTag($data: BuiltinTagCreateInput!) {
  BuiltinTagCreate(data: $data) { ok }
}
"""


async def _get_id(client: InfrahubClient, kind: str, name: str) -> str:
    node = await client.get(kind=kind, name__value=name)
    return node.id


class TestObjectOwnersAndSourcesFilters:
    @pytest.fixture
    async def branch(
        self,
        branch_api: BranchAPI,
        infrahub_client: InfrahubClient,
        data_rbac: RbacHandle,
    ) -> AsyncGenerator[str]:
        # The prefix has none of the words the tests locate by, as the branch selector shows the name on every page.
        name = generate_random_branch_name("lineage")
        await branch_api.create(name)

        operations = {"id": await _get_id(infrahub_client, "CoreAccountGroup", OPERATIONS_TEAM)}
        engineering = {"id": await _get_id(infrahub_client, "CoreAccountGroup", ENGINEERING_TEAM)}
        pop_builder = {"id": await _get_id(infrahub_client, "CoreAccount", POP_BUILDER)}
        crm_sync = {"id": await _get_id(infrahub_client, "CoreAccount", "crm-sync")}

        tags = [
            {
                "name": {"value": OPERATIONS_TAG, "owners": [engineering]},
                "description": {"value": "Owned by operations"},
                "node_metadata": {"owners": [operations], "sources": [pop_builder]},
            },
            {
                "name": {"value": ENGINEERING_TAG},
                "description": {"value": "Owned by engineering", "sources": [crm_sync]},
                "node_metadata": {"owners": [engineering]},
            },
            {"name": {"value": PLAIN_TAG}, "description": {"value": "No owner and no source"}},
        ]
        for tag in tags:
            await infrahub_client.execute_graphql(query=TAG_CREATE, variables={"data": tag}, branch_name=name)

        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    @staticmethod
    async def _expect_tags(page: Page, *, visible: list[str], hidden: list[str]) -> None:
        for tag in visible:
            await expect(page.get_by_role("link", name=tag, exact=True)).to_be_visible()
        for tag in hidden:
            await expect(page.get_by_role("link", name=tag, exact=True)).not_to_be_visible()

    @staticmethod
    async def _open_filter_entry(page: Page, entry: str) -> None:
        await page.get_by_role("button", name=FILTER_BUTTON).click()
        await page.get_by_role("listbox", name="Filter fields").get_by_role("option", name=entry, exact=True).click()

    @staticmethod
    async def _pick(page: Page, list_name: str, node: str) -> None:
        nodes: Locator = page.get_by_role("listbox", name=list_name)
        await page.get_by_role("searchbox", name="Search").last.fill(node)
        await nodes.get_by_role("option", name=node, exact=True).click()
        await page.get_by_role("button", name="Apply").click()

    async def test_filter_by_owner_and_by_source_of_the_nodes(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/BuiltinTag?branch={branch}")
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG], hidden=[])

        # Owners and Sources come after Updated by in the menu
        await admin_page.get_by_role("button", name=FILTER_BUTTON).click()
        entries = admin_page.get_by_role("listbox", name="Filter fields").get_by_role("option")
        await expect(entries).to_have_text(
            ["Name", "Description", "Created at", "Updated at", "Created by", "Updated by", "Owners", "Sources"]
        )

        # one owner, picked from the list with its search; the filter starts on Apply
        await entries.filter(has_text="Owners").click()
        await admin_page.get_by_role("searchbox", name="Search").last.fill(OPERATIONS_TEAM)
        owners = admin_page.get_by_role("listbox", name="Owners")
        await expect(owners.get_by_role("option")).to_have_text([OPERATIONS_TEAM])
        await owners.get_by_role("option", name=OPERATIONS_TEAM, exact=True).click()
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG], hidden=[])
        await admin_page.get_by_role("button", name="Apply").click()

        await expect(admin_page.get_by_role("row", name=f"Owners is {OPERATIONS_TEAM}", exact=True)).to_be_visible()
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG], hidden=[ENGINEERING_TAG, PLAIN_TAG])

        # change the owner from its tag
        await admin_page.get_by_role("row", name=f"Owners is {OPERATIONS_TEAM}", exact=True).click()
        await expect(
            admin_page.get_by_role("listbox", name="Owners").get_by_role("option", name=OPERATIONS_TEAM, exact=True)
        ).to_have_attribute("aria-selected", "true")
        await self._pick(admin_page, "Owners", ENGINEERING_TEAM)

        await expect(admin_page.get_by_role("row", name=f"Owners is {ENGINEERING_TEAM}", exact=True)).to_be_visible()
        await self._expect_tags(admin_page, visible=[ENGINEERING_TAG], hidden=[OPERATIONS_TAG, PLAIN_TAG])

        # a source filter next to the owner filter: no tag has both
        await self._open_filter_entry(admin_page, "Sources")
        await self._pick(admin_page, "Sources", POP_BUILDER)

        await expect(admin_page.get_by_role("row", name=f"Sources is {POP_BUILDER}", exact=True)).to_be_visible()
        await self._expect_tags(admin_page, visible=[], hidden=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG])

        # without the owner filter, the source filter gives the tag of that source
        await (
            admin_page.get_by_role("row", name=f"Owners is {ENGINEERING_TEAM}", exact=True)
            .get_by_role("button", name="Remove")
            .click()
        )
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG], hidden=[ENGINEERING_TAG, PLAIN_TAG])

        await admin_page.get_by_test_id("filter-reset-button").click()
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG], hidden=[])

    async def test_filter_by_owner_and_by_source_of_an_attribute(self, admin_page: Page, branch: str) -> None:
        await admin_page.goto(f"/objects/BuiltinTag?branch={branch}")
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG], hidden=[])

        # "owner is" from the Filter menu
        await self._open_filter_entry(admin_page, "Name")
        form = admin_page.get_by_test_id("attribute-filter-form")
        await expect(form).to_be_visible()
        await admin_page.get_by_role("button", name="select a condition").click()
        await admin_page.get_by_role("option", name="owner is", exact=True).click()
        await self._pick(admin_page, "Owners", ENGINEERING_TEAM)

        await expect(
            admin_page.get_by_role("row", name=f"Name owner is {ENGINEERING_TEAM}", exact=True)
        ).to_be_visible()
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG], hidden=[ENGINEERING_TAG, PLAIN_TAG])

        # a value filter on the same attribute keeps the owner filter
        await self._open_filter_entry(admin_page, "Name")
        await admin_page.get_by_role("button", name="select a condition").click()
        await admin_page.get_by_role("option", name="contains", exact=True).click()
        await form.get_by_role("textbox").fill("engineering")
        await form.get_by_role("button", name="Apply").click()

        await expect(admin_page.get_by_role("row", name="Name contains engineering", exact=True)).to_be_visible()
        await expect(
            admin_page.get_by_role("row", name=f"Name owner is {ENGINEERING_TEAM}", exact=True)
        ).to_be_visible()
        await self._expect_tags(admin_page, visible=[], hidden=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG])

        await admin_page.get_by_test_id("filter-reset-button").click()
        await self._expect_tags(admin_page, visible=[OPERATIONS_TAG, ENGINEERING_TAG, PLAIN_TAG], hidden=[])

        # "source is" from the column header
        await admin_page.get_by_role("button", name="Description", exact=True).click()
        await admin_page.get_by_role("menuitem", name="Filter").click()
        await admin_page.get_by_role("button", name="select a condition").click()
        await admin_page.get_by_role("option", name="source is", exact=True).click()
        await self._pick(admin_page, "Sources", CRM_SYNC)

        await expect(
            admin_page.get_by_role("row", name=f"Description source is {CRM_SYNC}", exact=True)
        ).to_be_visible()
        await self._expect_tags(admin_page, visible=[ENGINEERING_TAG], hidden=[OPERATIONS_TAG, PLAIN_TAG])

        # the filter is in the URL: the list keeps it after a reload
        await admin_page.reload()
        await expect(
            admin_page.get_by_role("row", name=f"Description source is {CRM_SYNC}", exact=True)
        ).to_be_visible()
        await self._expect_tags(admin_page, visible=[ENGINEERING_TAG], hidden=[OPERATIONS_TAG, PLAIN_TAG])
