"""Port of frontend/app/tests/e2e/proposed-changes/proposed-changes_checks.spec.ts.

/proposed-changes checks (a serial flow): create a proposed change against a
branch that changes a backbone circuit, open its CI Pipeline tab and verify the
checks summary lists every check type, then delete the proposed change.

Serial handling: both tests share the `pc-checks` proposed change the first one
creates and the class-scoped `checks_branch` it is opened against. They live in
one class and the chain relies on pytest's default definition-order collection
(see the README's serial-specs gotcha). The checks (repository / data / schema /
artifact / generator / user validators) come from the demo-edge repository and
the demo dataset behind it. The branch is cut once the import has run the
targeted `check_device` check for every member, so the proposed change does not
run it; the branch fixture waits for those runs.

Once the repository import has run the check on main, a proposed change runs it
again only for a reason such as a change to data that the check's query reads.
So the source branch is cut from main after the repository import (which brings
the `backbone_link_redundancy` check definition along) and drains one backbone
circuit, a node that check reads.

The screenshot-only reload/poll loop (gated on UPDATE_DOCS_SCREENSHOTS in the
source, where checks are async and the page is reloaded until they appear) is
ported faithfully.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

import pytest
from constants import BACKBONE_LINK_REDUNDANCY_DEFINITION
from helpers import Deadline, generate_random_branch_name, save_screenshot_for_docs
from playwright.async_api import expect

pytestmark = pytest.mark.shard_branches_repo

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Page

PROPOSED_CHANGE_NAME = "pc-checks"


class TestProposedChangesChecks:
    @pytest.fixture(scope="class")
    async def checks_branch(self, infrahub_client: InfrahubClient, check_device_instances: None) -> AsyncGenerator[str]:
        name = generate_random_branch_name("pc-checks-")
        await infrahub_client.branch.create(branch_name=name, sync_with_git=False)
        circuits = await infrahub_client.filters(kind="InfraCircuit", role__value="backbone", branch=name, limit=1)
        circuits[0].status.value = "drained"
        await circuits[0].save()
        yield name
        await infrahub_client.branch.delete(branch_name=name)

    async def test_should_display_checks_on_a_proposed_change(
        self, admin_page: Page, infrahub_client: InfrahubClient, checks_branch: str
    ) -> None:
        await admin_page.goto("/proposed-changes/new")

        # create a new proposed change
        await expect(admin_page.get_by_role("heading", name="Create a proposed change")).to_be_visible()
        await admin_page.get_by_label("Name *").fill(PROPOSED_CHANGE_NAME)
        await admin_page.get_by_label("Source Branch *").click()
        await admin_page.get_by_role("option", name=checks_branch).click()
        await admin_page.get_by_role("button", name="Open").click()
        await expect(admin_page.get_by_text("Proposed change created")).to_be_visible()

        # the branch drains a backbone circuit, so the user check that reads backbone circuits runs
        proposed_change = await infrahub_client.get(kind="CoreProposedChange", name__value=PROPOSED_CHANGE_NAME)
        # Waiting for every validator to complete, not for the first one to appear, gives the other definitions that the
        # pipeline submitted time to create their validators, so an unexpected one fails the assertion below.
        deadline = Deadline(f"the user validators on the proposed change {PROPOSED_CHANGE_NAME} to complete")
        while not (
            validators := await infrahub_client.filters(
                kind="CoreUserValidator", proposed_change__ids=[proposed_change.id], prefetch_relationships=True
            )
        ) or any(validator.state.value != "completed" for validator in validators):
            await deadline.tick(pause=2)
        assert [validator.check_definition.peer.name.value for validator in validators] == [
            BACKBONE_LINK_REDUNDANCY_DEFINITION
        ]

        await admin_page.get_by_label("Tabs").get_by_text("CI Pipeline").click()
        if os.environ.get("UPDATE_DOCS_SCREENSHOTS"):
            await expect(admin_page.get_by_test_id("checks-summary")).to_be_visible()
            while (
                await admin_page.get_by_role("button", name=re.compile(r"^Data Integrity")).is_hidden()
                or await admin_page.get_by_role("button", name=re.compile(r"^Schema Integrity")).is_hidden()
            ):
                # checks are async, we must wait for them
                await admin_page.reload()
                await expect(admin_page.get_by_label("Tabs").get_by_text("CI Pipeline")).to_be_visible()
                await expect(admin_page.get_by_test_id("checks-summary")).to_be_visible()
        checks_summary = admin_page.get_by_test_id("checks-summary")
        await expect(checks_summary.get_by_role("button", name="Run all checks again")).to_be_visible()
        await expect(checks_summary.get_by_text("Artifact", exact=True)).to_be_visible()
        await expect(checks_summary.get_by_text("Data", exact=True)).to_be_visible()
        await expect(checks_summary.get_by_text("Generator", exact=True)).to_be_visible()
        await expect(checks_summary.get_by_text("Repository", exact=True)).to_be_visible()
        await expect(checks_summary.get_by_text("Schema", exact=True)).to_be_visible()
        await expect(checks_summary.get_by_text("User-defined", exact=True)).to_be_visible()
        assert "/checks" in admin_page.url

        await save_screenshot_for_docs(admin_page, "topics/proposed_change/pc_tab_checks")

    async def test_should_delete_proposed_changes(self, admin_page: Page, checks_branch: str) -> None:
        await admin_page.goto("/proposed-changes")
        await admin_page.get_by_test_id(f"actions-row-button-{PROPOSED_CHANGE_NAME}").click()
        await admin_page.get_by_test_id("delete-row-button").click()
        await expect(admin_page.get_by_test_id("modal-delete")).to_be_visible()
        await admin_page.get_by_test_id("modal-delete-confirm").click()
        await expect(admin_page.get_by_text("Proposed changes pc-checks deleted")).to_be_visible()
