# Quickstart: Validate the List View Export

Runnable scenarios that show the feature works end to end. The expected behavior is defined in [contracts/export-dialog.md](contracts/export-dialog.md) and [contracts/csv-file.md](contracts/csv-file.md); this guide only says what to do and what to check.

## Prerequisites

1. Start Infrahub and load the demo schema and data:

   ```bash
   uv run invoke dev.start --wait
   uv run invoke dev.load-infra-schema
   uv run invoke dev.load-infra-data
   ```

2. Run the frontend from the working tree:

   ```bash
   cd frontend/app && pnpm dev
   ```

3. Sign in as `admin`.
4. Keep Excel, LibreOffice Calc or Google Sheets at hand for scenario 12.

## Scenarios

### 1. Export a filtered list (User Story 1, scenario 1)

1. Open the device list, filter it on one site and reveal one extra column.
2. Click Export, then Export in the dialog.

**Check:**

- The file name matches `InfraDevice_main_<timestamp>.csv`.
- The row count equals the list's total count.
- The order matches the list.
- The columns are `id,hfid,display_label,kind`, followed by the visible columns, including the revealed one.

### 2. Generic list (scenario 2)

Export a generic kind's list that contains nodes of two kinds.

**Check:** The `kind` column holds each node's own kind.

### 3. IPAM lists (scenario 3)

1. Export the IP prefix list of a namespace.
2. Open a prefix that has available ranges, then export its child prefixes tab.

**Check:**

- Each file contains only that namespace's or that prefix's prefixes, and no available rows.
- The rows are in the same order as the tab.
- The metadata checkbox is disabled, with its tooltip.

### 4. Limit refusal (scenario 4)

With the dataset from scenario 9, clear the filters, so that more than 10,000 nodes match, and click Export.

**Check:** The dialog shows the count and the limit, and nothing is downloaded.

### 5. Time-machine date (scenario 5)

1. Set the time-machine date to before a change you made.
2. Export the list.

**Check:** The file holds the old values, and the file name carries that date.

### 6. Cancel (scenario 6)

Start an export of a few thousand nodes and close the dialog while the progress bar moves.

**Check:** No file is downloaded.

### 7. Metadata (scenario 7)

Turn on Include metadata.

**Check:** The file ends with `created_at,updated_at,created_by,updated_by`, filled in.

### 8. Semicolon separator (scenario 8)

1. Pick Semicolon and export.
2. Reopen the dialog.

**Check:**

- The columns are separated by `;`.
- A cardinality-many relationship cell keeps the commas between its peers, unquoted.
- Semicolon is preselected when the dialog reopens.

### 9. Time to export 10,000 nodes (SC-001)

1. Create 10,000 nodes of one demo kind with a short SDK script that uses `client.create(...)` in an `InfrahubBatch`. Pick a kind whose default list columns include at least one relationship column; check this in the list view first.
2. Open that list with the default columns, click Export, then Export in the dialog.
3. Time from that click to the finished download. Repeat three times.

**Check:** The median is under 1 minute.

Record the page size used and the result in [research.md](research.md) R7. If the median is over 1 minute, try a larger `EXPORT_PAGE_SIZE`. If that doesn't bring it under, lower `EXPORT_NODE_LIMIT` and update the spec, the contracts and the docs in the same commit.

### 10. Empty list (FR-009)

Filter the list to match nothing.

**Check:** Export is disabled, and its tooltip says `No nodes match the filters`.

### 11. Selected rows (User Story 2)

1. Select three rows and click Export in the selection toolbar.
2. Then, with the rows still selected, click Export in the list view toolbar.

**Check:**

- The first file holds those three nodes.
- The second file holds all matching nodes.

### 12. Opening the file (SC-004)

Open a file that contains an accented name and a value starting with `=`:

- in Excel, by double-clicking it, once with the separator that matches the region
- in LibreOffice Calc
- in Google Sheets, through File, then Import

**Check:**

- Every value is in its own column.
- The accented name displays correctly.
- The `=` value shows as text.

### 13. Signed out (FR-007)

With anonymous access enabled, open a list view without signing in.

**Check:** There is no Export button.

## Automated checks

```bash
# Unit and component tests for the new rules, hook and components
cd frontend/app && pnpm test src/entities/nodes/object

# Frontend CI gate
cd frontend && pnpm exec biome ci .
cd frontend/app && pnpm knip && pnpm exec betterer ci

# E2E tests for the object list and IPAM exports
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_list_export.py tests/e2e/ipam/test_ip_prefix_list_export.py

# Documentation
uv run invoke docs.lint
```
