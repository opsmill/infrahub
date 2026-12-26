# Implementation Plan: Export a List View to a CSV File

**Branch**: `list-view-csv-export-infp-45` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/infp-45-list-view-csv-export/spec.md`

## Summary

Users export a list view to a CSV file from an Export button in the list view toolbar. The browser does all the work, and no node, record or copy of the file is stored:

1. It fixes one moment: the time-machine date, or the moment the export starts.
2. It reads the count, and refuses above 10,000 nodes.
3. It reads the matching nodes page by page through a new GraphQL query built from the list's kind, filters, sort and visible columns.
4. It turns each node into a row by the cell rules of the spec.
5. It writes the file with the chosen separator, quoting, formula guard and byte-order mark.
6. It starts the download.

The same button serves the object lists and the IPAM lists. The role-management pages render the same toolbar, but the button is hidden there, because their tables ignore the column-visibility parameters ([research.md](research.md) R15). IPAM lists get the fixed scope and the column order they show through new optional toolbar props. When the list's kind is `BuiltinIPPrefix` or `BuiltinIPAddress`, as on the IPAM lists, the metadata option is disabled, because the query for these kinds returns no node metadata ([research.md](research.md) R16).

## Technical Context

**Language/Version**: TypeScript 6 and React 19 (frontend); Python 3.14 (E2E tests only).

**Primary Dependencies**: existing only.

- `json-to-graphql-query` and the GraphQL client in `shared/api/graphql/client.ts` for requests.
- `date-fns` to convert dates to UTC ISO 8601.
- jotai `atomWithStorage` for the remembered separator.
- react-aria `ProgressBar`, through `react-aria-components`, which the app already uses.
- `@infrahub/ui`: `Modal`, `Button`, `Checkbox`, `Tooltip`.
- The app's `shared/components/aria/radio-group.tsx`.

**Storage**: N/A. One value in browser storage: the chosen separator ([data-model.md](data-model.md)).

**Testing**:

- Vitest in browser mode (unit tests for the rules and the use case, component tests for the button and dialog).
- pytest-playwright E2E suite (`tests/e2e/`), with `page.expect_download()`.

**Target Platform**: Infrahub web UI, served by the Infrahub server.

**Project Type**: Web application. This change touches `frontend/app` and adds tests in `tests/e2e` and a page in `docs/`.

**Performance Goals**: SC-001, an export of 10,000 nodes with the default columns in under 1 minute. Pages of `EXPORT_PAGE_SIZE` nodes (500 to start) are read one after another, 20 requests for 10,000 nodes. The first implementation task measures this and tunes the page size ([quickstart.md](quickstart.md) scenario 9).

**Constraints**:

- No new mutation, query field, schema change, permission, configuration setting, REST endpoint or dependency.
- Every request uses the same branch and `at` moment (FR-005).
- No partial file is ever offered for download (FR-023).
- The Export button is added to `ObjectsManagerToolbar`. The object list and the two IPAM managers (which serve the IPAM list pages and a prefix's tabs) show it. The five role-management pages render the toolbar without the button, because their tables ignore the column-visibility parameters.

**Scale/Scope**:

- At most 10,000 nodes per export, which is a file of a few MB held in browser memory until the download.
- New frontend modules:
  - one API module
  - one model module
  - four rules
  - one use case
  - one hook
  - one atom
  - two components
- Small changes to shared code:
  - an optional `baseFilters` prop on `ObjectsManagerToolbar`, which the IPAM managers pass
  - an Export action in the selection toolbar (P2)
- Two E2E test files, one docs page and one changelog fragment.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*

| Principle | Status | How the design complies |
|---|---|---|
| I. Schema-Driven Integrity | Pass | Read-only. The columns come from the schema and the list's column settings. No schema change, and no generated file is edited. |
| II. Branch-Safe by Default | Pass | Every request carries the current branch and one fixed `at` moment (R5). Nothing is written. |
| III. Type Safety & Explicit Contracts | Pass | Typed params and a discriminated result for the use case ([data-model.md](data-model.md)). Responses are narrowed with type guards, not `as`. The contracts are in [contracts/](contracts/). |
| IV. Test Discipline | Pass | Vitest unit tests for every rule and the use case, and component tests for the button and dialog. Two E2E tests (object list, IPAM tab) check the downloaded file, as user-facing features require (R17). |
| V. Query Performance & Efficiency | Pass, with one deviation | Reads in pages with `limit`/`offset` variables, and selects only the exported fields. The deviation is listed under Complexity Tracking. |
| VI. Security & Input Boundaries | Pass | Authorization stays at the API: the same GraphQL checks as the list view (FR-008). The formula guard (FR-018) protects the person who opens the file. The stored separator is validated before use. |
| VII. Simplicity & Maintainability | Pass | One query path for every list. No new dependency. The progress bar and download function stay local until a second caller appears (R12). Existing patterns are reused for the atom, the disabled button with a tooltip, and the radio group. |
| Documentation | Pass | A new `docs/docs/objects/export-to-csv.mdx` (R18). No architecture change, so `dev/knowledge/` is unchanged. |
| Changelog | Pass | One `added` fragment through the `creating-changelog-entries` skill. |

**Gates crossed from `AGENTS.md` "Ask First": none.** There is no database or GraphQL schema change, no new GraphQL query or mutation field, no new REST endpoint, no new dependency, no CI change and no authentication or authorization change.

**Post-design re-check:** Unchanged, and all gates pass. The design added one decision taken with the user: no metadata on IPAM lists, which keeps the feature frontend-only.

## Project Structure

### Documentation (this feature)

```text
specs/infp-45-list-view-csv-export/
├── spec.md
├── plan.md              # This file
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
├── contracts/           # Phase 1
│   ├── export-dialog.md
│   ├── csv-file.md
│   └── graphql-requests.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
frontend/app/src/
├── entities/nodes/object/
│   ├── api/
│   │   └── get-objects-for-export-from-api.ts        # new: one page of nodes for the export
│   ├── domain/
│   │   ├── model/
│   │   │   └── object-export.ts                      # new: constants, CsvSeparator, ExportColumn
│   │   ├── rules/
│   │   │   ├── get-export-columns.ts                 # new (+ .test.ts)
│   │   │   ├── get-export-cell-value.ts              # new (+ .test.ts)
│   │   │   ├── build-csv-file.ts                     # new (+ .test.ts)
│   │   │   ├── get-export-file-name.ts               # new (+ .test.ts)
│   │   │   └── order-export-fields.ts                # new (+ .test.ts): a table's fixed column order
│   │   └── use-cases/
│   │       └── export-objects.ts                     # new (+ .test.ts): count, limit, page loop, progress, cancel; params and result types
│   └── ui/
│       ├── hooks/
│       │   ├── use-export-objects.ts                 # new: dialog state, AbortController, download
│       │   └── use-object-export-source.ts           # new: list context, sort, visible fields, auth (two callers)
│       ├── queries/
│       │   └── object-export.constants.ts            # new: EXPORT_PAGE_SIZE
│       ├── object-export/
│       │   ├── csv-separator.atom.ts                 # new
│       │   ├── export-objects-button.tsx             # new (+ .test.tsx)
│       │   └── export-objects-dialog.tsx             # new (+ .test.tsx), with the local progress bar
│       ├── objects-manager-toolbar.tsx               # changed: Export button, optional baseFilters and columnOrder props
│       └── object-table/toolbar/
│           ├── object-table-toolbar.tsx                    # changed (P2): renders the Export action
│           └── actions/objects/toolbar-export-action.tsx   # new (P2): Export selected rows
├── entities/ipam/ip-prefixes/ui/ip-prefix-manager.tsx     # changed: pass baseFilters and the table's column order to the toolbar
├── entities/ipam/ip-prefixes/ui/ip-prefix-table.tsx       # changed: exports IP_PREFIX_TABLE_COLUMN_ORDER
├── entities/ipam/ip-addresses/ui/ip-address-manager.tsx   # changed: pass baseFilters and the table's column order to the toolbar
└── entities/ipam/ip-addresses/ui/ip-address-table.tsx     # changed: exports IP_ADDRESS_TABLE_COLUMN_ORDER

backend/
├── infrahub/graphql/resolvers/ipam.py                # changed: a later page no longer repeats the previous page's last item (T036)
└── tests/component/graphql/queries/test_ipam.py      # changed: paging tests for IP prefixes and IP addresses

tests/e2e/
├── objects/test_object_list_export.py                # new (shard_sites_b, data_sites)
└── ipam/test_ip_prefix_list_export.py                # new (shard_foundation, data_ipam_pools)

docs/
├── docs/objects/export-to-csv.mdx                    # new
├── docs/objects/overview.mdx                         # changed: "In this section" list
└── sidebars.ts                                       # changed: Objects group

changelog/
├── <fragment>.added.md                               # new, through the creating-changelog-entries skill
└── +ip-list-page-repeats-previous.fixed.md           # new: the IPAM resolver fix (T036)
```

**Structure Decision**: The new code lives in the `nodes/object` entity, following its api/domain/ui layers (`dev/knowledge/frontend/entities-structure.md`):

- The `api/` module imports only `shared/` and this entity's `domain/model`.
- The rules are pure, with no React, jotai or browser storage.
- The use case composes the count use case and the new API module.
- The UI holds the browser-only parts: storage, the download and the abort controller.

Keeping the code in the entity avoids the open question of whether one entity's use case may call another's.

### Key implementation notes

- **Toolbar wiring.** `ExportObjectsButton` reads these sources. It renders nothing when the user is not signed in, or when the table ignores the column-visibility parameters (`supportsColumnVisibility` is false), as on the role-management pages, relationship tabs and proposed changes:
  - `useObjectTableContext()`: `selectedSchema`, `filters`, `columnSurface` and `supportsColumnVisibility`
  - `useSort(selectedSchema).customSort`
  - `useColumnVisibility` with the list's surface
  - `useObjectsCount` with `[...baseFilters, ...filters]`
  - `useCurrentBranch()`, `datetimeAtom` and `useAuth()`

  The button follows `ObjectCreateFormTrigger` for the disabled state with a tooltip.
- **IPAM fixed scope.** `IpPrefixManager` and `IpAddressManager` pass their `baseFilters` to `ObjectsManagerToolbar` as well as to their tables (R3). The export removes `include_available` from the combined filters.
- **IPAM metadata.** The dialog disables the metadata checkbox when the kind is in `KINDS_WITHOUT_NODE_METADATA`: `BuiltinIPPrefix` and `BuiltinIPAddress` (R16).
- **Columns.**
  - **Visible fields:** `columnSchemas.filter((field) => columnVisibility[field.name] !== false)` from `useColumnVisibility`, ordered by `orderExportFields` with the table's fixed column order on the IPAM lists (R8).
  - **File columns:** `getExportColumns` adds the four core columns first and the metadata columns last, and removes the non-exportable attribute kinds (R8).
- **Use case flow** (`exportObjects`):
  1. Count at `atDate`. Return `refused` above the limit, or `empty` at 0.
  2. Loop: check `signal`, read a page, map each edge to a row with `getExportCellValue`, call `onProgress`.
  3. Stop when `read >= total` or a page is shorter than the page size.
  4. Check `signal` again before returning `completed`.
- **Hook** (`useExportObjects`):
  - Owns the dialog state from [data-model.md](data-model.md) and an `AbortController`. The dialog's `onOpenChange(false)` aborts it.
  - Fixes `atDate = datetime ?? new Date()` when Export is clicked.
  - On `completed`, calls `buildCsvFile` and `getExportFileName`, then the local download function (Blob, object URL, an anchor added to the page while it is clicked, revoke 40 seconds later).
- **Selection export (P2).** `ObjectTableToolbar` gets an Export action that opens the same dialog with the selected IDs. The use case sends them as the `ids` variable, with the list's sort, so the file follows the list's order (R14).
- **Constants** follow `dev/guidelines/constants.md`. `EXPORT_NODE_LIMIT`, the separators and the metadata column names live in `domain/model/object-export.ts`. `EXPORT_PAGE_SIZE` lives in `ui/queries/object-export.constants.ts` and reaches the use case as its `limit` parameter, because `dev/knowledge/frontend/entities-structure.md` keeps page sizes out of the domain.
- **E2E tests:**
  - Capture the file with `async with page.expect_download() as info:`.
  - Read it with `csv.reader(open(path, encoding="utf-8-sig", newline=""))`.
  - Compare the row count and order with the list's count and rows.
  - Check that the IPAM tab file has no available rows.
- **Docs:** describe the button, the dialog options, the limit and the `infrahubctl object get <Kind> --output csv` alternative, the `utf-8-sig` note for scripts, and that metadata is not available on IPAM lists. Run `uv run invoke docs.lint`.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Performance Standards: "Avoid loading entire datasets into memory." The browser holds all rows until the download. | The file can only be offered for download once it is complete (FR-023), and nothing may be stored on the server (FR-024). | Streaming to the browser's download manager needs a server endpoint (R1). The 10,000-node limit bounds the data to a few MB. |

## Phase status

- Phase 0, research: complete ([research.md](research.md)). No open questions. During research, the user decided that metadata is disabled on IPAM lists; the spec records this.
- Phase 1, design: complete. [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md).
- Agent context update: skipped. `CLAUDE.md` holds no `<!-- SPECKIT START -->` / `<!-- SPECKIT END -->` markers. It only includes `AGENTS.md`, which keeps no per-feature plan reference.
- Phase 2: run `/speckit-tasks`.
