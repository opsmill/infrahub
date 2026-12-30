"""Review staged changes and applied migrations on disposable inventory branches."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from helpers import Deadline, generate_random_branch_name, save_screenshot_for_docs
from playwright.async_api import expect

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from helpers import BranchAPI
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Locator, Page

pytestmark = [
    pytest.mark.shard_foundation,
    pytest.mark.browser_context_args(viewport={"width": 1440, "height": 1100}),
]

PRE_MERGE_CHECK_TIMEOUT_MS = 90_000


async def run_pre_merge_checks(merge: Locator) -> None:
    await merge.get_by_role("button", name="Run pre-merge schema checks").click()
    await expect(merge).to_contain_text("The merge into main would pass", timeout=PRE_MERGE_CHECK_TIMEOUT_MS)


def asset_schema(**serial_options: bool | str) -> dict[str, object]:
    asset = {
        "namespace": "Inventory",
        "name": "Asset",
        "display_label": "{{ name__value }}",
        "attributes": [
            {"name": "name", "kind": "Text"},
            {"name": "serial", "kind": "Text", **serial_options},
        ],
    }
    return {"version": "1.0", "nodes": [asset]}


async def stage_asset_schema(client: InfrahubClient, branch: str, **serial_options: bool | str) -> str:
    staged = await client.schema.stage(schemas=[asset_schema(**serial_options)], branch=branch)
    assert staged.schema_change_id, staged.errors
    return staged.schema_change_id


@pytest.fixture
async def branch(branch_api: BranchAPI) -> AsyncGenerator[str]:
    name = generate_random_branch_name("migration-")
    await branch_api.create(name)
    yield name
    await branch_api.delete(name)


@pytest.fixture
async def asset_branch(branch: str, infrahub_client: InfrahubClient) -> str:
    loaded = await infrahub_client.schema.load(
        schemas=[asset_schema(optional=True)], branch=branch, wait_until_converged=True
    )
    assert loaded.schema_updated, loaded.errors
    return branch


@pytest.mark.browser_context_args(viewport={"width": 1440, "height": 1360})
class TestStagedSchema:
    async def test_apply_rechecks_data_created_after_the_preview(
        self, admin_page: Page, infrahub_client: InfrahubClient, asset_branch: str
    ) -> None:
        await stage_asset_schema(infrahub_client, asset_branch, optional=False)
        await admin_page.goto(f"/staged-schema?branch={asset_branch}")
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()
        await admin_page.get_by_role("button", name="Apply to the branch").click()
        dialog = admin_page.get_by_role("dialog")
        await expect(dialog).to_be_visible()

        asset = await infrahub_client.create(kind="InventoryAsset", branch=asset_branch, name="late-router")
        await asset.save()
        await dialog.get_by_role("button", name="Apply", exact=True).click()
        await expect(admin_page.get_by_text("Apply was refused", exact=True)).to_be_visible()
        await admin_page.reload()
        await expect(admin_page.get_by_role("button", name="Apply again")).to_be_disabled()
        validations = admin_page.get_by_role("region", name="Validation results")
        await expect(validations.get_by_role("link", name="late-router")).to_be_visible()
        schema = await infrahub_client.schema.get(kind="InventoryAsset", branch=asset_branch, refresh=True)
        assert schema.get_attribute(name="serial").optional is True
        await save_screenshot_for_docs(admin_page, "schema_migration_apply_refused")

    async def test_fix_missing_value_and_recalculate(
        self, admin_page: Page, infrahub_client: InfrahubClient, asset_branch: str
    ) -> None:
        asset = await infrahub_client.create(kind="InventoryAsset", branch=asset_branch, name="edge-router")
        await asset.save()
        await stage_asset_schema(infrahub_client, asset_branch, optional=False)

        await admin_page.goto(f"/staged-schema?branch={asset_branch}")
        apply = admin_page.get_by_role("button", name="Apply to the branch")
        result = admin_page.get_by_role("list", name="Result of the schema change")
        await expect(result).to_contain_text("1 object is missing serial")
        await expect(apply).to_be_disabled()
        validations = admin_page.get_by_role("region", name="Validation results")
        failing_asset = validations.get_by_role("link", name="edge-router")
        await expect(failing_asset).to_have_attribute(
            "href", f"/objects/InventoryAsset/{asset.id}?branch={asset_branch}"
        )
        migration = admin_page.get_by_role("row").filter(has_text="InventoryAsset.serial.optional")
        await expect(migration).to_contain_text("Planned")
        await save_screenshot_for_docs(admin_page, "schema_migration_missing_value")

        await failing_asset.click()
        await admin_page.get_by_test_id("edit-button").click()
        await admin_page.get_by_label("sheet").get_by_label("Serial").fill("SN-0042")
        await admin_page.get_by_role("button", name="Save").click()
        await expect(admin_page.get_by_test_id("object-details")).to_contain_text("SN-0042")

        await admin_page.goto(f"/staged-schema?branch={asset_branch}")
        await expect(result).to_contain_text("Data changed since the calculation")
        await admin_page.get_by_role("button", name="Recalculate impact").click()
        await expect(result).to_contain_text("Ready to apply")
        await expect(validations).to_contain_text("Passed")
        await expect(failing_asset).to_be_hidden()
        await expect(apply).to_be_enabled()
        await admin_page.reload()
        await expect(result).to_contain_text("Applying would change no data")
        await expect(validations).to_contain_text("Passed")
        await save_screenshot_for_docs(admin_page, "schema_migration_recalculated")


class TestSchemaMigrations:
    async def test_staged_schema_blocks_merge_without_creating_a_revision(
        self, admin_page: Page, infrahub_client: InfrahubClient, branch: str
    ) -> None:
        await stage_asset_schema(infrahub_client, branch, optional=True)

        history_url = f"/branches/{branch}/schema-migrations"
        await admin_page.goto(history_url)
        merge = admin_page.get_by_role("region", name="Merge into main")
        await expect(merge).to_contain_text("Merge into main is blocked")
        await expect(admin_page.get_by_text("No schema revisions on this branch")).to_be_visible()
        await save_screenshot_for_docs(admin_page, "schema_migration_blocked_merge")

        await merge.get_by_role("link", name="staged schema").click()
        await expect(admin_page).to_have_url(re.compile(rf"/staged-schema\?branch={branch}$"))
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()
        discard = admin_page.get_by_role("button", name="Discard staged schema")
        await discard.click()
        dialog = admin_page.get_by_role("dialog")
        await expect(dialog).to_contain_text(f"The schema and data on {branch} stay unchanged.")
        await save_screenshot_for_docs(admin_page, "schema_migration_discard")
        await dialog.get_by_role("button", name="Keep it staged").click()
        await expect(dialog).to_be_hidden()
        await admin_page.reload()
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()

        await discard.click()
        await dialog.get_by_role("button", name="Discard staged schema").click()
        await expect(admin_page.get_by_text("No staged schema", exact=True)).to_be_visible()
        await admin_page.goto(history_url)
        await run_pre_merge_checks(merge)
        await expect(admin_page.get_by_text("No schema revisions on this branch")).to_be_visible()

    async def test_recover_from_a_link_to_a_replaced_change(
        self, admin_page: Page, infrahub_client: InfrahubClient, asset_branch: str
    ) -> None:
        change_id = await stage_asset_schema(infrahub_client, asset_branch, optional=False)
        url = f"/schema-migrations?branch={asset_branch}&schema_change={change_id}"
        await admin_page.goto(url)
        details = admin_page.get_by_role("article")
        await expect(details).to_contain_text("This change is still staged.")
        await details.get_by_role("link", name="Review the staged schema").click()
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()

        replacement_id = await stage_asset_schema(infrahub_client, asset_branch, state="absent")
        assert replacement_id != change_id
        await admin_page.goto(url)
        await expect(details).to_contain_text("This branch has no schema change with this ID.")
        await save_screenshot_for_docs(admin_page, "schema_migration_replaced")
        await details.get_by_role("button", name="View the newest schema revision").click()
        await expect(details.get_by_role("button", name="Add the kind InventoryAsset")).to_be_visible()
        await expect(admin_page).to_have_url(re.compile(rf"/schema-migrations\?branch={asset_branch}$"))

    async def test_preview_removal_apply_and_navigate_revisions(
        self, admin_page: Page, infrahub_client: InfrahubClient, asset_branch: str
    ) -> None:
        asset = await infrahub_client.create(
            kind="InventoryAsset", branch=asset_branch, name="core-router", serial="SN-0088"
        )
        await asset.save()
        change_id = await stage_asset_schema(infrahub_client, asset_branch, state="absent")

        await admin_page.goto(f"/staged-schema?branch={asset_branch}")
        await expect(admin_page.get_by_text("Ready to apply", exact=True)).to_be_visible()
        details = admin_page.get_by_role("article")
        removal = details.get_by_role("button", name="Remove the attribute serial")
        await removal.click()
        operations = details.get_by_role("region", name="1 operation")
        migration = operations.get_by_role("row").filter(has_text="InventoryAsset.serial")
        await expect(migration).to_contain_text("would delete 1 value on 1 object of InventoryAsset")
        await expect(migration).to_contain_text("Planned")
        await save_screenshot_for_docs(admin_page, "schema_migration_removal_preview")

        await admin_page.get_by_role("button", name="Apply to the branch").click()
        await admin_page.get_by_role("dialog").get_by_role("button", name="Apply", exact=True).click()
        await expect(admin_page.get_by_text("No staged schema", exact=True)).to_be_visible()
        deadline = Deadline("the API to reflect the removal of InventoryAsset.serial")
        while True:
            schema = await infrahub_client.schema.get(kind="InventoryAsset", branch=asset_branch, refresh=True)
            if "serial" not in schema.attribute_names:
                break
            await deadline.tick()
        assert schema.attribute_names == ["name"]
        remaining_asset = await infrahub_client.get(kind="InventoryAsset", id=asset.id, branch=asset_branch)
        assert remaining_asset.name.value == "core-router"

        await admin_page.goto(f"/schema-migrations?branch={asset_branch}&schema_change={change_id}")
        await removal.click()
        await expect(details.get_by_role("region", name="Schema diff")).to_contain_text("serial")
        await expect(migration).to_contain_text("Applied")
        await save_screenshot_for_docs(admin_page, "schema_migration_applied")

        older = admin_page.get_by_role("button", name=re.compile(r"^Older:"))
        await older.click()
        await details.get_by_role("button", name="Add the kind InventoryAsset").click()
        await expect(details.get_by_role("region", name="Schema diff")).to_contain_text("serial")
        await expect(older).to_be_disabled()
        await admin_page.get_by_role("button", name=re.compile(r"^Newer:")).press("Enter")
        await expect(removal).to_be_visible()
        await expect(admin_page).to_have_url(re.compile(f"schema_change={change_id}"))

        merge = admin_page.get_by_role("region", name="Merge into main")
        await run_pre_merge_checks(merge)
        await expect(merge).to_contain_text("2 schema revisions → 2 operations → 1 migration")
        await save_screenshot_for_docs(admin_page, "schema_migration_merge_preview")
