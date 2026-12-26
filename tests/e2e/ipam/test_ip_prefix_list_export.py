"""CSV export from the IP prefix lists.

Exports the child prefixes tab of 10.0.0.0/8, where the list shows the available ranges between
the child prefixes, and the prefix list of the default namespace, then reads the downloaded file
back with the csv module. IpamIPPrefix is the only kind that inherits from BuiltinIPPrefix here, so
both lists export IpamIPPrefix, whose list query returns node metadata, and the dialog's metadata
option is enabled.

The tests only read data, so they run as Admin against main with no throwaway branch;
`data_ipam_pools` provides 10.0.0.0/8 and its three /16 child prefixes.
"""

from __future__ import annotations

import csv
import re
from typing import TYPE_CHECKING

import pytest
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from pathlib import Path

    from data.handles import IpamPoolsHandle
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Locator, Page


def _read_csv(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as csv_file:
        return list(csv.reader(csv_file, delimiter=","))


async def _read_list_count(table: Locator) -> int:
    """Read the count in the list's footer, rendered as a number followed by "count" or "counts"."""
    count_cell = table.get_by_text(re.compile(r"^counts?$")).locator("..")
    await expect(count_cell).to_have_text(re.compile(r"^[\d,]+\s*counts?$"))
    return int(re.sub(r"\D", "", await count_cell.inner_text()))


async def _open_export_dialog(page: Page) -> Locator:
    await page.get_by_role("button", name="Export", exact=True).click()
    dialog = page.get_by_role("dialog", name="Export to CSV", exact=True)
    await expect(dialog).to_be_visible()
    return dialog


async def _download_export(page: Page, dialog: Locator, tmp_path: Path) -> Path:
    async with page.expect_download() as download_info:
        await dialog.get_by_role("button", name="Export", exact=True).click()
    download = await download_info.value
    path = tmp_path / download.suggested_filename
    await download.save_as(path)
    await expect(dialog).to_be_hidden()
    return path


class TestIpPrefixListExport:
    async def test_export_child_prefixes_without_available_rows(
        self, admin_page: Page, data_ipam_pools: IpamPoolsHandle, tmp_path: Path
    ) -> None:
        prefix_table = admin_page.get_by_test_id("ip-prefix-table")
        child_prefix_links = prefix_table.get_by_test_id("identifier-cell").get_by_role("link")

        # open the child prefixes tab, which shows available ranges between the child prefixes
        await admin_page.goto("/ipam")
        await admin_page.get_by_test_id("identifier-cell").get_by_role("link", name="10.0.0.0/8").click()
        await admin_page.get_by_role("link", name="Children").click()
        await expect(prefix_table.get_by_test_id("ip-prefix-available").first).to_be_visible()

        # the tab fits on one page, so every child prefix is on screen
        list_count = await _read_list_count(prefix_table)
        await expect(child_prefix_links).to_have_count(list_count)
        prefixes_on_screen = [label.strip() for label in await child_prefix_links.all_inner_texts()]

        dialog = await _open_export_dialog(admin_page)
        await expect(dialog.get_by_role("checkbox", name="Include metadata")).to_be_enabled()
        path = await _download_export(admin_page, dialog, tmp_path)

        header, *rows = _read_csv(path)
        display_label_index = header.index("display_label")
        kind_index = header.index("kind")
        assert [row[display_label_index] for row in rows] == prefixes_on_screen
        assert {row[kind_index] for row in rows} == {"IpamIPPrefix"}

    async def test_export_prefix_list_of_the_default_namespace(
        self,
        admin_page: Page,
        data_ipam_pools: IpamPoolsHandle,
        infrahub_client: InfrahubClient,
        tmp_path: Path,
    ) -> None:
        prefix_table = admin_page.get_by_test_id("ip-prefix-table")

        await admin_page.goto("/ipam")
        await expect(
            prefix_table.get_by_test_id("identifier-cell").get_by_role("link", name="10.0.0.0/8")
        ).to_be_visible()
        list_count = await _read_list_count(prefix_table)

        dialog = await _open_export_dialog(admin_page)
        path = await _download_export(admin_page, dialog, tmp_path)

        header, *rows = _read_csv(path)
        assert len(rows) == list_count

        # The prefix list has no namespace column, so the namespace's prefixes are read from the API.
        namespace = await infrahub_client.get(kind="IpamNamespace", name__value="default")
        namespace_prefixes = await infrahub_client.filters(kind="BuiltinIPPrefix", ip_namespace__ids=[namespace.id])
        id_index = header.index("id")
        assert {row[id_index] for row in rows} <= {prefix.id for prefix in namespace_prefixes}
