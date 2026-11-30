---
description: "Task list for exporting a list view to a CSV file"
---

# Tasks: Export a List View to a CSV File

**Input**: Design documents from `specs/infp-45-list-view-csv-export/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Included. The constitution (principle IV) requires E2E tests for user-facing features, and the plan adds unit and component tests. Write each test task before its implementation task and watch it fail.

**Organization**: Tasks are grouped by user story, so each story can be built and checked on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: The user story the task belongs to (US1, US2)

## Path conventions

- **Frontend source:** `frontend/app/src/`.
- **Frontend test helpers:** `frontend/app/tests/`, which contains `components/render.tsx`, `components/utils.ts` (`initPointerTracking` for tooltips) and `fake/*.ts` (schema and node factories).
- **E2E tests:** `tests/e2e/`.
- **Frontend rules to follow:**
  - `dev/knowledge/frontend/entities-structure.md` for the api/domain/ui layers. `domain/` never imports React, TanStack, jotai or browser storage.
  - `dev/guidelines/frontend/naming-conventions.md`.
  - `dev/guidelines/constants.md`.
  - `dev/guides/frontend/writing-unit-tests.md` and `writing-component-tests.md`: one `// GIVEN`, `// WHEN` and `// THEN` per test, co-located `*.test.ts(x)`, `vi.mock` and `vi.mocked`.
- **E2E rules:** `tests/e2e/README.md` and `dev/guides/frontend/writing-e2e-tests.md`. Each file has one `pytestmark` shard and `async` tests.
- **Comments and docstrings:** `dev/guidelines/code-doc-style.md`.
- **Code citations:** cite code by module and symbol, never by line number.

---

## Phase 1: Setup

**Purpose**: A working toolchain, a green baseline, and a measured page size before any code is written.

- [X] T001 Install the frontend dependencies with `cd frontend/app && pnpm install`. If `pnpm` is missing, use `npx -y pnpm@10.33.2` (the `packageManager` version in `frontend/package.json`). Ask the user before installing anything globally.
- [X] T002 Record the baseline, and note any failures that exist before the change:
  - `cd frontend/app && pnpm test src/entities/nodes/object src/entities/nodes/columns src/entities/ipam`
  - `uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_list.py tests/e2e/ipam/test_ip_prefix_list.py`
- [ ] T003 Measure how long the export's page requests take for 10,000 nodes ([research.md](research.md) R7):
  1. Start a dev stack with the demo data: `uv run invoke dev.start --wait`, `uv run invoke dev.load-infra-schema`, `uv run invoke dev.load-infra-data`.
  2. With a throwaway SDK script kept in the session scratchpad (not committed), create 10,000 nodes of one demo kind whose default list columns include at least one relationship column. Use `client.create(...)` in an `InfrahubBatch`.
  3. Time the page query from [contracts/graphql-requests.md](contracts/graphql-requests.md) section 2 for that kind and its default columns, over offsets 0 to 9,999. Use page sizes 200, 500 and 1,000, a fixed `at`, and the SDK's `execute_graphql` with `branch_name` and `at`.
  4. Record the three totals in research.md R7, and pick the page size for T004.

  **Status (2026-11-30): deferred.** The shell points at the user's running instance (`INFRAHUB_ADDRESS`), and creating 10,000 nodes there needs the user's approval. `EXPORT_PAGE_SIZE` starts at 500. Baseline from T002: 47 test files and 304 tests passed in `src/entities/nodes/object`, `src/entities/nodes/columns` and `src/entities/ipam`; the E2E baseline runs with the feature image in T033.

  If no page size brings the total under 45 seconds, which leaves time to build the file within SC-001's 1 minute, stop and report to the user before lowering `EXPORT_NODE_LIMIT`.

---

## Phase 2: Foundational (domain, API and use case shared by both stories)

**Purpose**: The pure rules, the page query and the use case that both the main export (US1) and the selection export (US2) call.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Model

- [X] T004 Create `frontend/app/src/entities/nodes/object/domain/model/object-export.ts` with the constants and types from [data-model.md](data-model.md):
  - `EXPORT_NODE_LIMIT = 10_000`
  - `EXPORT_PAGE_SIZE`, set to the page size chosen in T003, or `500` if T003 could not run
  - `CSV_SEPARATORS = [",", ";"] as const`
  - `type CsvSeparator = "," | ";"`
  - `DEFAULT_CSV_SEPARATOR: CsvSeparator = ","`
  - `EXPORT_METADATA_COLUMNS = ["created_at", "updated_at", "created_by", "updated_by"] as const`, "in this order"
  - `NON_EXPORTABLE_ATTRIBUTE_KINDS`, built from `ATTRIBUTE_KIND.PASSWORD`, `.HASHED_PASSWORD`, `.JSON`, `.LIST` and `.ANY` in `entities/schema/domain/model/attribute-kind.ts`
  - `type ExportColumn = { name: string; source: "core" | "attribute" | "relationship" | "metadata"; attributeKind?: string; cardinality?: "one" | "many" }`
  - a type guard `isCsvSeparator(value: unknown): value is CsvSeparator`

  Export only what other modules import (`knip` flags the rest).

  **Note:** `EXPORT_PAGE_SIZE` later moved to `ui/queries/object-export.constants.ts` (see T021). The model also holds `EXPORT_CORE_COLUMNS` (`id`, `hfid`, `display_label`, `kind`) and `EXPORT_TIME_ZONE = "UTC"`, because two rules each use them. `CsvSeparator` is derived from `CSV_SEPARATORS`, which gives the same `"," | ";"` type.

### Tests for the rules and the use case (write first, watch them fail)

- [X] T005 [P] Write unit tests for `getExportColumns` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-columns.test.ts`. Build the field schemas with the factories in `frontend/app/tests/fake/schema.ts`. Cases:
  - The first four columns are `id`, `hfid`, `display_label`, `kind`, with `source: "core"`.
  - The visible fields follow in the order given.
  - An attribute of kind Password, HashedPassword, JSON, List or Any is never a column.
  - An attribute carries its `attributeKind`, and a relationship its `cardinality`.
  - With `includeMetadata: true`, the last four columns are `created_at`, `updated_at`, `created_by`, `updated_by` with `source: "metadata"`; with `false`, there are none.
- [X] T006 [P] Write unit tests for `getExportCellValue` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-cell-value.test.ts`. Cover every row of the "Cell values" table in [contracts/csv-file.md](contracts/csv-file.md):
  - **HFID:** joined by `__`; empty for `null`.
  - **Core columns:** `kind` from `__typename`.
  - **Dropdown:** writes `value`, not `label`.
  - **DateTime:** `2026-11-30T15:05:00+01:00` becomes `2026-11-30T14:05:00Z`; an unparseable value is written unchanged.
  - **Boolean:** `true` and `false`.
  - **Number:** `0` is written as `0`, not empty.
  - **Empty values:** `null` and `""` become an empty cell.
  - **Cardinality-one peer:** HFID joined by `__`, else the display label, else the ID; empty when there is no peer.
  - **Cardinality-many peers:** joined by a comma and a space.
  - **Metadata:** dates in UTC ISO 8601; accounts as their display label; empty when null.
- [X] T007 [P] Write unit tests for `buildCsvFile` in `frontend/app/src/entities/nodes/object/domain/rules/build-csv-file.test.ts`. Cases:
  - The output starts with `﻿`.
  - Every line, the last one included, ends with `\r\n`.
  - Cells are joined with the given separator.
  - Every row of the "Escaping" table in [contracts/csv-file.md](contracts/csv-file.md), for both separators. This includes `-5` and `+3.2` staying unchanged, and a value that starts with a tab or a carriage return getting the `'` prefix.
  - The formula guard runs before quoting: `=a,b` becomes `"'=a,b"`.
- [X] T008 [P] Write unit tests for `getExportFileName` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-file-name.test.ts`. Cases:
  - `("InfraDevice", "main", new Date("2026-11-30T14:05:00Z"))` gives `InfraDevice_main_2026-11-30T14-05-00Z.csv`.
  - Branch `feature/x` gives `feature-x`.
  - Each of `/ \ : * ? " < > |` and a control character is replaced by `-`.
  - The timestamp is in UTC whatever the browser's time zone.
- [X] T009 [P] Write unit tests for `exportObjects` in `frontend/app/src/entities/nodes/object/domain/use-cases/export-objects.test.ts`. Mock `getObjectsCount` and `getObjectsForExportFromApi` with `vi.mock`. Cases:
  - **Refused:** a count above `EXPORT_NODE_LIMIT` returns `{ status: "refused", count, limit }` and reads no page.
  - **Empty:** a count of 0 returns `{ status: "empty" }`.
  - **Pages:**
    - Pages are requested with `offset` 0, `EXPORT_PAGE_SIZE` and so on, and the loop stops at the count or at a short page.
    - `onProgress(read, total)` is called after each page.
    - The rows are in the order received.
  - **Same arguments everywhere:** every call receives the same `atDate` and `branchName`. The count and the pages receive the same filters, with any `include_available` filter removed.
  - **Selection:** `ids` is passed to the count and to every page when set.
  - **Cancellation:** a signal aborted before the second page returns `{ status: "cancelled" }` without requesting it.
  - **Errors:** an API error is thrown, not swallowed.

### Implementation

- [X] T010 [P] Implement `getExportColumns({ fields, includeMetadata })` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-columns.ts`:
  - `fields` is the visible `FieldSchema[]` (`entities/schema/domain/model/schema.ts`), in screen order.
  - Tell relationships from attributes with `entities/schema/domain/rules/is-relationship-schema.ts::isRelationshipSchema`.
  - Make T005 pass.
- [X] T011 [P] Implement `getExportCellValue(node, edgeMetadata, column)` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-cell-value.ts`:
  - Use `date-fns` (`parseISO`, `isValid`) for dates, and write UTC as `yyyy-MM-dd'T'HH:mm:ss'Z'`.
  - Narrow API values with type guards, not `as` (constitution III).
  - Make T006 pass.
- [X] T012 [P] Implement `buildCsvFile({ header, rows, separator })` in `frontend/app/src/entities/nodes/object/domain/rules/build-csv-file.ts`:
  - The formula guard pattern for numbers is `^[+-]?\d+(\.\d+)?$`.
  - Quote a cell when it contains the separator, `"`, `\r` or `\n`, and double each `"` inside it.
  - Make T007 pass.
- [X] T013 [P] Implement `getExportFileName(kind, branchName, atDate)` in `frontend/app/src/entities/nodes/object/domain/rules/get-export-file-name.ts`. Make T008 pass.
- [X] T014 [P] Implement `getObjectsForExportFromApi({ kind, columns, filters, sort, ids, includeMetadata, limit, offset, branchName, atDate })` in `frontend/app/src/entities/nodes/object/api/get-objects-for-export-from-api.ts`, following [contracts/graphql-requests.md](contracts/graphql-requests.md) section 2:
  - Build the query with `jsonToGraphQLQuery`, as `entities/nodes/object/api/get-objects-from-api.ts::getObjectsQuery` does.
  - Declare `$limit`, `$offset` and, only when `ids` is set, `$ids`.
  - Build arguments with `shared/api/graphql/utils.ts::addFiltersToRequest` and `::addOrderByToRequest`.
  - Select `nodeCoreFragment`, `{ value }` per attribute column, and the peer shapes per relationship column.
  - Add `node_metadata { created_at updated_at created_by { display_label } updated_by { display_label } }` on the edge only when `includeMetadata` is true.
  - Run it with `graphqlClient.query` and `context: { branch: branchName, date: atDate }`.
  - Import only `shared/` and this entity's `domain/model`.

  **Note:** The context also sets `processErrorMessage: () => {}`, as the count request does, so a failed page is not shown both as a toast and in the dialog.
- [X] T015 Implement `exportObjects(params: ExportObjectsParams): Promise<ExportObjectsResult>` in `frontend/app/src/entities/nodes/object/domain/use-cases/export-objects.ts`, and export both types from this file. The params are the fields listed in [data-model.md](data-model.md) "ExportObjectsParams". The result is the four variants in "ExportObjectsResult". The flow:
  1. Remove `include_available` filters.
  2. Count with `entities/nodes/object/domain/use-cases/get-objects-count.ts::getObjectsCount`, passing `atDate` (and `ids` when set).
  3. Return `refused` above `EXPORT_NODE_LIMIT`, or `empty` at 0.
  4. Loop over pages: check `signal.aborted`, call `getObjectsForExportFromApi`, map each edge with `getExportCellValue`, call `onProgress`.
  5. Check `signal.aborted` once more.
  6. Return `completed` with the rows.

  If `getObjectsCount` cannot take `ids` today, add it as an optional parameter passed through `getObjectsCountFromApi` without changing existing callers. Make T009 pass. Depends on T004, T011 and T014.

**Checkpoint**: `cd frontend/app && pnpm test src/entities/nodes/object/domain` is green.

---

## Phase 3: User Story 1 - Export a filtered list view (Priority: P1) 🎯 MVP

**Goal**: An Export button in the list view toolbar opens a dialog. The dialog has the separator and metadata options, shows progress, and downloads the CSV file of every node that matches the list's filters, with its visible columns.

**Independent Test**: Filter the device list, export it, and compare the file with the list: the same number of nodes, in the same order, with the same columns ([quickstart.md](quickstart.md) scenario 1).

### Tests for User Story 1 (write first, watch them fail)

- [X] T016 [P] [US1] Write component tests for `ExportObjectsDialog` in `frontend/app/src/entities/nodes/object/ui/object-export/export-objects-dialog.test.tsx`, using the texts in [contracts/export-dialog.md](contracts/export-dialog.md). Mock `exportObjects`. Cases:
  - **Separator:** the radio group preselects the stored separator, falls back to comma for an invalid stored value, and saves the new choice.
  - **Metadata:** the checkbox is off on open. It is disabled, with the tooltip `Metadata is not available for IP prefixes and IP addresses.`, when the kind is `BuiltinIPPrefix` or `BuiltinIPAddress` (changed by T038; it first checked the IPAM column surfaces).
  - **Progress:** `Counting nodes…`, then `Read <read> of <total> nodes`.
  - **Messages:** the refused, empty and failed messages.
  - **Closing:** closing the dialog while reading aborts the signal, and no download starts.
  - **Download:** on `completed`, the download starts with the name from `getExportFileName`.

  Use `initPointerTracking` for the tooltip case.
- [X] T017 [P] [US1] Write component tests for `ExportObjectsButton` in `frontend/app/src/entities/nodes/object/ui/object-export/export-objects-button.test.tsx`. Mock `useAuth` and `useObjectsCount`. Cases:
  - It renders nothing when the user isn't signed in.
  - At a count of 0, it is disabled and focusable, with the tooltip `No nodes match the filters`.
  - Otherwise it is enabled, and a click opens the dialog.
- [X] T018 [P] [US1] Write the E2E test `tests/e2e/objects/test_object_list_export.py`, with `pytestmark = pytest.mark.shard_sites_b` and the `data_sites` fixture. One `TestObjectListExport` class, logged in with `admin_page`. Each test captures the file with `async with page.expect_download() as info:`, saves it, and reads it with `csv.reader(open(path, encoding="utf-8-sig", newline=""), delimiter=...)`. Tests:
  1. A device list filtered on one site, with one extra column revealed through the columns picker:
     - The header is `id,hfid,display_label,kind` followed by the visible columns in screen order.
     - The row count equals the list's count.
     - The `name` values are in the list's order.
     - The file name matches `^InfraDevice_main_\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z\.csv$`.
  2. With Include metadata on and the semicolon separator, the last four header cells are the metadata columns, and the separator is `;`.
  3. A filter that matches nothing leaves the Export button disabled.

  **Note:** InfraDevice has no field hidden by default, so test 1 opens the list with `?hide_columns=description,type` and reveals `description` through the columns picker; it also checks that `type` is not exported.
- [X] T019 [P] [US1] Write the E2E test `tests/e2e/ipam/test_ip_prefix_list_export.py`, with `pytestmark = pytest.mark.shard_foundation` and the `data_ipam_pools` fixture. Tests:
  1. On the child prefixes tab of `10.0.0.0/8`, export:
     - The file contains only that prefix's child prefixes, with no available rows, in the tab's order.
     - The metadata checkbox is disabled.
  2. Export the IP prefix list of the default namespace. Every row's prefix belongs to that namespace, and the count equals the list's count.

### Implementation for User Story 1

- [X] T020 [P] [US1] Create `csvSeparatorAtom` in `frontend/app/src/entities/nodes/object/ui/object-export/csv-separator.atom.ts`:
  - Create it with `atomWithStorage<CsvSeparator>("csv-export-separator", DEFAULT_CSV_SEPARATOR, undefined, { getOnInit: true })`, following `entities/navigation/stores/search-case-sensitive.atom.ts::searchCaseSensitiveAtom`.
  - Readers fall back to `DEFAULT_CSV_SEPARATOR` when `isCsvSeparator` rejects the stored value.
- [X] T021 [US1] Implement `useExportObjects` in `frontend/app/src/entities/nodes/object/ui/hooks/use-export-objects.ts`:
  - Keep the dialog state from [data-model.md](data-model.md) "Export dialog states".
  - Create an `AbortController` per run, and expose `cancel()`, which aborts it.
  - Fix `atDate = datetime ?? new Date()` from `shared/stores/time.atom.ts::datetimeAtom` when the run starts.
  - Call `exportObjects`.
  - On `completed`, call `buildCsvFile` and `getExportFileName`, then a function local to this file that:
    1. creates a `Blob` of type `text/csv;charset=utf-8`
    2. creates an object URL and clicks an anchor with `download` set, added to the page while it is clicked (T040)
    3. revokes the URL 40 seconds later (T040)

  Depends on T013, T015 and T020.

  **Note:** `EXPORT_PAGE_SIZE` (500) moved to `ui/queries/object-export.constants.ts` and reaches `exportObjects` as the new `limit` param; `start` builds the columns with `getExportColumns`; `downloaded` and `cancelled` close the dialog, which returns the state to `options`; T040 changed the object URL's revoke from the next task to 40 seconds after the click.
- [X] T022 [US1] Implement `ExportObjectsDialog` in `frontend/app/src/entities/nodes/object/ui/object-export/export-objects-dialog.tsx`, following [contracts/export-dialog.md](contracts/export-dialog.md):
  - Use the `Modal` from `@infrahub/ui`; `onOpenChange(false)` calls `cancel()`.
  - Use `shared/components/aria/radio-group.tsx::RadioGroup` and `::Radio` for the separator, bound to `csvSeparatorAtom`.
  - Use the `Checkbox` from `@infrahub/ui` for metadata, disabled with a `Tooltip` for the `BuiltinIPPrefix` and `BuiltinIPAddress` kinds (T038).
  - Show progress with a small progress bar built on react-aria `ProgressBar`, defined in this file ([research.md](research.md) R12).
  - Take as props `kind`, `columns`, `filters`, `sort`, an optional `ids` and the open state. (T038 removed the `columnSurface` prop.)

  Make T016 pass. Depends on T021.

  **Note:** The dialog takes the visible `fields` instead of `columns`, because the metadata option is chosen in the dialog; its title is `Export selected nodes to CSV` when `ids` is set.
- [X] T023 [US1] Implement `ExportObjectsButton({ baseFilters })` in `frontend/app/src/entities/nodes/object/ui/object-export/export-objects-button.tsx`:
  - Read `useObjectTableContext()` for `selectedSchema`, `filters`, `columnSurface` and `supportsColumnVisibility`.
  - Read `useSort(selectedSchema).customSort`.
  - Read `useColumnVisibility` with the list's surface, and take the visible fields as `columnSchemas.filter((field) => columnVisibility[field.name] !== false)`. When `supportsColumnVisibility` is false, render nothing (T037; it first exported the default visible fields).
  - Read `useObjectsCount` with `[...baseFilters, ...filters]`, `useCurrentBranch()` and `useAuth()`.
  - Render nothing when signed out.
  - For the disabled state, follow `shared/components/form/object-create-form-trigger.tsx::ObjectCreateFormTrigger` (`Button isDisabledAndFocusable` inside `Tooltip`).
  - Build the columns with `getExportColumns`, and open `ExportObjectsDialog`.

  Make T017 pass. Depends on T010 and T022.

  **Note:** The context, sort, visible fields and auth are read through `ui/hooks/use-object-export-source.ts::useObjectExportSource`, shared with T028.
- [X] T024 [US1] In `frontend/app/src/entities/nodes/object/ui/objects-manager-toolbar.tsx::ObjectsManagerToolbar`:
  - Add an optional `baseFilters?: Array<Filter>` prop, defaulting to `[]`.
  - Render `<ExportObjectsButton baseFilters={baseFilters} />` just before `ObjectCreateFormTrigger`, which keeps `className="ml-auto"`, so the create button stays on the right.

  Depends on T023.
- [X] T025 [P] [US1] Pass `baseFilters` to `ObjectsManagerToolbar` in `frontend/app/src/entities/ipam/ip-prefixes/ui/ip-prefix-manager.tsx::IpPrefixManager` and `frontend/app/src/entities/ipam/ip-addresses/ui/ip-address-manager.tsx::IpAddressManager`, the same value they pass to their tables (FR-003). Depends on T024.

**Checkpoint**:

- T016–T019 pass.
- [quickstart.md](quickstart.md) scenarios 1–10, 12 and 13 behave as described.
- Run scenario 9 through the UI. If the median is over 1 minute, tune `EXPORT_PAGE_SIZE` first. If that's not enough, report to the user before lowering `EXPORT_NODE_LIMIT`. If the limit changes, update spec.md, contracts/ and the docs page in the same commit (`AGENTS.md`).

---

## Phase 4: User Story 2 - Export selected rows (Priority: P2)

**Goal**: Users export only the rows they selected, from the selection toolbar, with the same columns and cell rules.

**Independent Test**: Select three rows in a list, export them from the selection toolbar, and check that the file holds only those three nodes ([quickstart.md](quickstart.md) scenario 11).

### Tests for User Story 2 (write first, watch them fail)

- [X] T026 [P] [US2] Add component tests to `frontend/app/src/entities/nodes/object/ui/object-table/toolbar/object-table-toolbar.test.tsx`. Cases:
  - With rows selected, the toolbar shows an `Export` action.
  - Clicking it opens the dialog titled `Export selected nodes to CSV`.
  - The dialog receives the selected IDs.
- [X] T027 [US2] Add a test class `TestObjectListExportSelection` to `tests/e2e/objects/test_object_list_export.py`:
  1. Select three device rows and export them from the selection toolbar. The file has exactly those three `id` values, in the list's order.
  2. Keep them selected and export from the list view toolbar. The file has all matching nodes (FR-006).

  Same file as T018, so edit it after T018.

  **Note:** The two scenarios are two independent tests, so the second one selects its own three rows before it exports from the list view toolbar.

### Implementation for User Story 2

- [X] T028 [US2] Create `ToolbarExportAction({ selectedRows })` in `frontend/app/src/entities/nodes/object/ui/object-table/toolbar/actions/objects/toolbar-export-action.tsx`:
  - Follow `toolbar-delete-action.tsx::ToolbarDeleteAction` for the trigger.
  - Read the same table context, sort and columns as `ExportObjectsButton`. Extract the shared reading into a hook in `frontend/app/src/entities/nodes/object/ui/hooks/` only now that there are two callers.
  - Open `ExportObjectsDialog` with `ids = selectedRows.map((row) => row.id)` and the selection title.

  **Note:** `ObjectTableToolbar` cannot reach the IPAM base filters, so the selection export sends the selected IDs with the list's own filters only; the action renders nothing outside an `ObjectTableProvider` or when the table ignores the column-visibility parameters (`supportsColumnVisibility` is false), which covers relationship tabs (T037; it first checked `RELATIONSHIP_COLUMN_SURFACE`, which `ObjectRelationshipsManager` no longer sets).
- [X] T029 [US2] Render `<ToolbarExportAction selectedRows={selectedRows} />` in `frontend/app/src/entities/nodes/object/ui/object-table/toolbar/object-table-toolbar.tsx::ObjectTableToolbar`, next to the existing object actions. Make T026 and T027 pass. Depends on T028.

**Checkpoint**: T026 and T027 pass, and [quickstart.md](quickstart.md) scenario 11 behaves as described.

---

## Phase 5: Polish & Cross-Cutting Concerns

- [X] T030 [P] Write the user documentation page `docs/docs/objects/export-to-csv.mdx` with the `infrahub-docs` skill:
  - **Content:**
    - where the Export button is
    - the dialog options
    - what the file contains: the column order, how relationships and dates are written, and the formula guard
    - the 10,000-node limit and `infrahubctl object get <Kind> --output csv` for larger exports
    - the byte-order mark note: open the file with `utf-8-sig` in Python
    - that metadata is not available on IPAM lists
  - **Navigation:** add the page to the Objects group in `docs/sidebars.ts` and to the "In this section" list of `docs/docs/objects/overview.mdx`.
  - **Lint:** run `uv run invoke docs.lint`.
- [X] T031 [P] Add a towncrier `added` fragment with the `creating-changelog-entries` skill, for example `changelog/+list-view-csv-export.added.md`. The text says that list views, including IPAM lists, can be exported to a CSV file with the visible columns and the current filters, and that selected rows can be exported from the selection toolbar.
- [X] T032 Run the frontend CI gate and fix every finding. `knip` flags unused exports.
  - `cd frontend && pnpm exec biome ci .`
  - `cd frontend/app && pnpm knip && pnpm exec betterer ci && pnpm test`
- [ ] T033 Run the E2E files:

  ```bash
  uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_list_export.py tests/e2e/ipam/test_ip_prefix_list_export.py -s --pdb
  ```

  Then do the manual [quickstart.md](quickstart.md) scenario 12: open the file in Excel, LibreOffice Calc and Google Sheets (SC-004).
  **Status (2026-11-30):** E2E part done: 7 passed against image `infrahub:csv-export` (`test_object_list_export.py` 5, `test_ip_prefix_list_export.py` 2). Open: the manual check of scenario 12 in Excel, LibreOffice Calc and Google Sheets, which needs a person.
- [ ] T034 Update [research.md](research.md) R7 with the measured page size and export time. Grep `dev/specs/infp-45-list-view-csv-export/` for any figure the implementation changed, such as the limit, the page size or a dialog text, and update every file that repeats it.
  **Status (2026-11-30):** Spec set updated for the implementation (page size location, `buildCsvFile` signature, dialog states, selection filters, relationship surface), then again for the review fixes in Phase 6. Open: the measured page size and export time, which wait for T003.
- [ ] T035 Remind the user to run `/pre-ci`, and fix what it reports.

## Phase 6: Fixes from the pull request review

The review of the pull request found these issues. The user chose the fixes.

- [X] T036 Fix the IPAM list resolver so that a page after the first never repeats the last node of the previous page, in `backend/infrahub/graphql/resolvers/ipam.py::ipam_paginated_list_resolver`, with a regression test in `backend/tests/component/graphql/queries/test_ipam.py` and a `fixed` changelog fragment. An export of 501 IP prefixes wrote 502 rows.

  **Note:** The resolver now always drops the item before the page, and keeps it as the context for available prefixes and ranges only when the page holds at least one other item. The existing case `(limit=5, offset=6)` of `test_ipaddress_include_available_pagination` expected the repeated address; it moved to offset 5, the real last page. Pre-existing problems found and left for a follow-up: pages after the first get no end-of-page context, so they list available prefixes and ranges to the end of the parent; a gap between two pages shows on both; the `kinds` filter can return `limit + 1` items.
- [X] T037 Hide Export on tables that ignore the column-visibility parameters: `useObjectExportSource` returns `canExport` (signed in and `supportsColumnVisibility`), and `ToolbarExportAction` checks `supportsColumnVisibility`. This hides Export on the five role-management pages, whose tables show a fixed set of columns and send no sort. Revert the `RELATIONSHIP_COLUMN_SURFACE` change in `object-relationships-manager.tsx`.
- [X] T038 Disable the metadata option by kind instead of by column surface: `KINDS_WITHOUT_NODE_METADATA` in `domain/model/object-export.ts` holds `BuiltinIPPrefix` and `BuiltinIPAddress`, which also covers `/objects/BuiltinIPPrefix` and `/objects/BuiltinIPAddress`.
- [X] T039 Follow the IPAM tables' column order: export `IP_PREFIX_TABLE_COLUMN_ORDER` and `IP_ADDRESS_TABLE_COLUMN_ORDER`, pass them through the new `columnOrder` prop of `ObjectsManagerToolbar` and `ExportObjectsButton`, and apply them with the new rule `domain/rules/order-export-fields.ts::orderExportFields` (+ `.test.ts`).
- [X] T040 Add the download link to the page while it is clicked, and revoke the object URL 40 seconds after the click, in `ui/hooks/use-export-objects.ts`.
- [X] T041 State the 10,000-row limit in `changelog/+list-view-csv-export.added.md`, and state in `docs/docs/objects/export-to-csv.mdx` that the formula guard applies to every cell, that the role-management lists have no Export button, and that the metadata option is disabled for the two IPAM generic kinds.

The review also reported that a failed count shows the error twice. This is not the case: `getObjectsCountFromApi` already passes `processErrorMessage: () => {}`, so only the dialog shows it.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (Phase 1)**: none. T003 decides `EXPORT_PAGE_SIZE` for T004.
- **Foundational (Phase 2)**: needs Setup. Blocks both stories.
- **US1 (Phase 3)**: needs Foundational.
- **US2 (Phase 4)**: needs Foundational and T022, the dialog. T027 edits the E2E file created in T018.
- **Polish (Phase 5)**: needs the stories that ship.

### Within phases

- **Phase 2:**
  - T004 first.
  - T005–T009 (tests) before T010–T015.
  - T010–T014 in parallel.
  - T015 after T004, T011 and T014.
- **Phase 3:**
  - T016–T019 (tests) before T020–T025.
  - T020 can start at once.
  - Then T021, then T022, then T023, then T024, then T025.
- **Phase 4:** T026 and T027 before T028, then T029.

### Parallel opportunities

- **Phase 2:** T005, T006, T007, T008 and T009 together, then T010, T011, T012, T013 and T014 together.
- **US1:** T016, T017, T018 and T019 together. T020 alongside the tests.
- **Polish:** T030 and T031 together.

## Parallel Example: Phase 2

```bash
# Tests together:
Task: "Unit tests for getExportColumns in frontend/app/src/entities/nodes/object/domain/rules/get-export-columns.test.ts"
Task: "Unit tests for getExportCellValue in frontend/app/src/entities/nodes/object/domain/rules/get-export-cell-value.test.ts"
Task: "Unit tests for buildCsvFile in frontend/app/src/entities/nodes/object/domain/rules/build-csv-file.test.ts"
Task: "Unit tests for getExportFileName in frontend/app/src/entities/nodes/object/domain/rules/get-export-file-name.test.ts"
Task: "Unit tests for exportObjects in frontend/app/src/entities/nodes/object/domain/use-cases/export-objects.test.ts"

# Implementation building blocks together:
Task: "getExportColumns in frontend/app/src/entities/nodes/object/domain/rules/get-export-columns.ts"
Task: "getExportCellValue in frontend/app/src/entities/nodes/object/domain/rules/get-export-cell-value.ts"
Task: "buildCsvFile in frontend/app/src/entities/nodes/object/domain/rules/build-csv-file.ts"
Task: "getExportFileName in frontend/app/src/entities/nodes/object/domain/rules/get-export-file-name.ts"
Task: "getObjectsForExportFromApi in frontend/app/src/entities/nodes/object/api/get-objects-for-export-from-api.ts"
```

## Implementation Strategy

### MVP first (User Story 1)

1. Phase 1, including the T003 measurement, then Phase 2.
2. Phase 3 (US1). Validate with quickstart scenarios 1–10, 12 and 13.
3. US1 can ship on its own. The main Export ignores selection (FR-006), so nothing in US1 depends on US2.

### Incremental delivery

1. Foundation, then US1, then US2, each followed by its checkpoint.
2. Polish after the last story that ships in this change.

## Notes

- `[P]` tasks touch different files and depend on no unfinished task.
- Cite code by module and symbol, never by line number (`dev/guidelines/documentation.md`).
- Do not commit until the user asks (`/speckit-git-commit` or the `commit` skill).
