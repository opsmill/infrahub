"""CSV export from the /objects/InfraDevice list view.

Each test clicks Export, captures the file the browser downloads and reads it back with the csv
module, then compares it with what the list shows: the header with the visible columns in screen
order, the rows with the list's count and order. A selection narrows the export only when the
export starts from the selection toolbar.

The tests only read data, so they run as Admin against main with no throwaway branch; `data_sites`
provides the devices (six per site). InfraDevice has no field hidden by default, so the revealed
column is one that a shared link hid.
"""

from __future__ import annotations

import codecs
import csv
import re
from typing import TYPE_CHECKING

import pytest
from playwright.async_api import expect

pytestmark = pytest.mark.shard_sites_b

if TYPE_CHECKING:
    from pathlib import Path

    from data.handles import SitesHandle
    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Locator, Page

IDENTITY_COLUMNS = ["id", "hfid", "display_label", "kind"]
METADATA_COLUMNS = ["created_at", "updated_at", "created_by", "updated_by"]
DEVICE_FILE_NAME = re.compile(r"^InfraDevice_main_\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z\.csv$")
UTC_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DEVICE_ID_IN_URL = re.compile(r"/objects/InfraDevice/([^/?#]+)")


def _read_csv(path: Path, delimiter: str = ",") -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as csv_file:
        return list(csv.reader(csv_file, delimiter=delimiter))


def _read_header_line(path: Path) -> str:
    with path.open(encoding="utf-8-sig", newline="") as csv_file:
        return csv_file.readline().rstrip("\r\n")


def _starts_with_byte_order_mark(path: Path) -> bool:
    with path.open("rb") as csv_file:
        return csv_file.read(len(codecs.BOM_UTF8)) == codecs.BOM_UTF8


def _row_links(table: Locator) -> Locator:
    return table.get_by_test_id("identifier-cell").get_by_role("link")


async def _read_row_labels(table: Locator) -> list[str]:
    return [label.strip() for label in await _row_links(table).all_inner_texts()]


async def _read_row_id(row_link: Locator) -> str:
    href = await row_link.get_attribute("href") or ""
    match = DEVICE_ID_IN_URL.search(href)
    assert match, f"no device ID in the row link {href!r}"
    return match.group(1)


async def _read_row_ids(table: Locator) -> list[str]:
    return [await _read_row_id(row_link) for row_link in await _row_links(table).all()]


async def _read_list_count(table: Locator) -> int:
    """Read the count in the list's footer, rendered as a number followed by "count" or "counts"."""
    count_cell = table.get_by_text(re.compile(r"^counts?$")).locator("..")
    await expect(count_cell).to_have_text(re.compile(r"^[\d,]+\s*counts?$"))
    return int(re.sub(r"\D", "", await count_cell.inner_text()))


async def _expect_column_headers_in_order(
    table: Locator, infrahub_client: InfrahubClient, field_names: list[str]
) -> None:
    """Fail unless the device table's column headers show the labels of these fields, in this order."""
    device_schema = await infrahub_client.schema.get(kind="InfraDevice")
    labels = {
        field.name: field.label or field.name for field in [*device_schema.attributes, *device_schema.relationships]
    }
    # Column headers precede every row of the table, so the labels have to match them in order.
    await expect(table.get_by_role("button")).to_contain_text([labels.get(name, name) for name in field_names])


async def _select_rows(table: Locator, positions: list[int]) -> list[str]:
    """Select rows in the given click order, and return their IDs in the list's order."""
    cells = table.get_by_test_id("identifier-cell")
    for position in positions:
        await cells.nth(position).locator("label").click()
    return [await _read_row_id(cells.nth(position).get_by_role("link")) for position in sorted(positions)]


async def _open_export_dialog(page: Page, trigger: Locator, title: str) -> Locator:
    await trigger.click()
    dialog = page.get_by_role("dialog", name=title, exact=True)
    await expect(dialog).to_be_visible()
    return dialog


async def _download_export(page: Page, dialog: Locator, tmp_path: Path) -> tuple[str, Path]:
    """Start the export from the dialog, save the downloaded file and return its suggested name and path."""
    async with page.expect_download() as download_info:
        await dialog.get_by_role("button", name="Export", exact=True).click()
    download = await download_info.value
    path = tmp_path / download.suggested_filename
    await download.save_as(path)
    await expect(dialog).to_be_hidden()
    return download.suggested_filename, path


class TestObjectListExport:
    async def test_export_filtered_list_with_the_visible_columns_in_screen_order(
        self,
        admin_page: Page,
        data_sites: SitesHandle,
        infrahub_client: InfrahubClient,
        tmp_path: Path,
    ) -> None:
        table = admin_page.get_by_test_id("object-items")
        columns_button = admin_page.get_by_role("button", name=re.compile(r"^Columns"))
        columns_menu = admin_page.get_by_role("menu", name="Toggle columns")
        visible_column_items = columns_menu.get_by_role("menuitem", name=re.compile(r"\bvisible$"))

        # open a shared link that hides two columns
        await admin_page.goto("/objects/InfraDevice?hide_columns=description,type")
        await expect(table.get_by_role("link", name="den1-edge1")).to_be_visible()

        # filter the list on one site
        await admin_page.get_by_role("button", name="Filter").click()
        await admin_page.get_by_role("listbox", name="Filter fields").get_by_role("option", name="Site").click()
        await expect(admin_page.get_by_test_id("relationship-filter-form")).to_be_visible()
        await admin_page.get_by_role("option", name="atl1").click()
        await admin_page.get_by_test_id("relationship-filter-form").get_by_role("button", name="Apply").click()
        await expect(admin_page.get_by_role("row", name=re.compile(r"Site.*is any of.*atl1"))).to_be_visible()
        await expect(table.get_by_role("link", name="den1-edge1")).not_to_be_visible()
        await expect(table.get_by_role("link", name="atl1-core1")).to_be_visible()

        # reveal one of the two hidden columns through the columns picker
        await columns_button.click()
        await columns_menu.get_by_role("menuitem", name="Description", exact=True).click()
        await expect(columns_menu.get_by_role("menuitem", name=re.compile(r"^Description\b.*visible$"))).to_be_visible()
        visible_column_count = await visible_column_items.count()
        await admin_page.keyboard.press("Escape")
        await expect(columns_button).to_have_attribute("aria-expanded", "false")
        await expect(admin_page).to_have_url(re.compile(r"hide_columns=type(&|$)"))

        # the list fits on one page, so every matching device is on screen
        list_count = await _read_list_count(table)
        await expect(_row_links(table)).to_have_count(list_count)
        names_on_screen = await _read_row_labels(table)

        dialog = await _open_export_dialog(
            admin_page, admin_page.get_by_role("button", name="Export", exact=True), "Export to CSV"
        )
        file_name, path = await _download_export(admin_page, dialog, tmp_path)

        assert DEVICE_FILE_NAME.match(file_name), file_name
        assert _starts_with_byte_order_mark(path)
        header, *rows = _read_csv(path)

        # the header: the identity columns, then the visible columns in screen order
        assert header[: len(IDENTITY_COLUMNS)] == IDENTITY_COLUMNS
        field_columns = header[len(IDENTITY_COLUMNS) :]
        assert "description" in field_columns
        assert "type" not in field_columns
        assert len(field_columns) == visible_column_count
        await _expect_column_headers_in_order(table, infrahub_client, field_columns)

        # the rows: as many as the list's count, in the list's order
        assert len(rows) == list_count
        name_index = header.index("name")
        assert [row[name_index] for row in rows] == names_on_screen

    async def test_export_with_metadata_and_the_semicolon_separator(
        self, admin_page: Page, data_sites: SitesHandle, tmp_path: Path
    ) -> None:
        await admin_page.goto("/objects/InfraDevice")
        await expect(admin_page.get_by_test_id("object-items").get_by_role("link", name="atl1-core1")).to_be_visible()

        dialog = await _open_export_dialog(
            admin_page, admin_page.get_by_role("button", name="Export", exact=True), "Export to CSV"
        )
        separator_group = dialog.get_by_role("radiogroup", name="Column separator")
        await separator_group.locator("label").filter(has_text="Semicolon (;)").click()
        await expect(separator_group.get_by_role("radio", name="Semicolon (;)")).to_be_checked()
        await dialog.locator("label").filter(has_text="Include metadata").click()
        await expect(dialog.get_by_role("checkbox", name="Include metadata")).to_be_checked()
        _, path = await _download_export(admin_page, dialog, tmp_path)

        header, *rows = _read_csv(path, delimiter=";")
        assert _read_header_line(path) == ";".join(header)
        assert header[: len(IDENTITY_COLUMNS)] == IDENTITY_COLUMNS
        assert header[-len(METADATA_COLUMNS) :] == METADATA_COLUMNS
        assert rows
        created_at_index = header.index("created_at")
        assert all(UTC_DATETIME.match(row[created_at_index]) for row in rows)

    async def test_export_button_is_disabled_when_no_node_matches_the_filters(
        self, admin_page: Page, data_sites: SitesHandle
    ) -> None:
        export_button = admin_page.get_by_role("button", name="Export", exact=True)

        await admin_page.goto("/objects/InfraDevice")
        await expect(export_button).to_be_enabled()

        await admin_page.get_by_placeholder("Search Device").fill("no-such-device")
        await expect(admin_page.get_by_text("No Device matches the current filters")).to_be_visible()
        await expect(export_button).to_be_disabled()


class TestObjectListExportSelection:
    async def test_export_selected_rows_from_the_selection_toolbar(
        self, admin_page: Page, data_sites: SitesHandle, tmp_path: Path
    ) -> None:
        table = admin_page.get_by_test_id("object-items")
        selection_toolbar = admin_page.get_by_test_id("object-table-toolbar")

        await admin_page.goto("/objects/InfraDevice")
        # clicked out of list order, so the file's order can only come from the list
        selected_ids = await _select_rows(table, [4, 2, 0])
        await expect(selection_toolbar.get_by_text("3 selected")).to_be_visible()

        dialog = await _open_export_dialog(
            admin_page,
            selection_toolbar.get_by_role("button", name="Export", exact=True),
            "Export selected nodes to CSV",
        )
        _, path = await _download_export(admin_page, dialog, tmp_path)

        header, *rows = _read_csv(path)
        id_index = header.index("id")
        assert [row[id_index] for row in rows] == selected_ids

    async def test_list_toolbar_exports_every_matching_node_while_rows_are_selected(
        self, admin_page: Page, data_sites: SitesHandle, tmp_path: Path
    ) -> None:
        table = admin_page.get_by_test_id("object-items")
        selection_toolbar = admin_page.get_by_test_id("object-table-toolbar")
        # The selection toolbar renders after the list view toolbar, so the first match is the list view toolbar's.
        list_export_button = admin_page.get_by_role("button", name="Export", exact=True).first

        await admin_page.goto("/objects/InfraDevice")
        selected_ids = await _select_rows(table, [4, 2, 0])
        await expect(selection_toolbar.get_by_text("3 selected")).to_be_visible()
        list_count = await _read_list_count(table)
        ids_on_screen = await _read_row_ids(table)

        dialog = await _open_export_dialog(admin_page, list_export_button, "Export to CSV")
        _, path = await _download_export(admin_page, dialog, tmp_path)

        header, *rows = _read_csv(path)
        id_index = header.index("id")
        exported_ids = [row[id_index] for row in rows]
        assert len(exported_ids) == list_count
        assert exported_ids[: len(ids_on_screen)] == ids_on_screen
        assert set(selected_ids) < set(exported_ids)
